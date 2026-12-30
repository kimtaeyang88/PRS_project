"""
<배치 추천 : 출고와 입고 묶기 규칙>

출고를 마친 기사가 차고지에 돌아오지 않고 공항에서 바로 입고 차를 받는 경우 계산

1. find_chain
    - 묶을 수 있는지 확인하고 시간 계산
2. chain_fits
    - 묶은 일정이 기사의 근무 구간과 다른 일정에 맞는지 확인

묶음 1건을 나타내는 Chain은 domain/service/assignment.py에 있음
"""

from collections.abc import Sequence
from datetime import datetime, timedelta

from ..driver import ConfirmedAssignment, WorkWindow
from ..enums import Leg, Terminal
from ..job import DriverJob
from ..rules import KST, PlanningRules
from ..service.assignment import Chain
from ..service.schedule import possible_intervals
from .shuttle_timetable import shuttle_arrival

# 가정 : 차를 넘긴 뒤 다음 차를 받을 때까지 공항에 머무는 최대 시간
MAX_AIRPORT_STAY = timedelta(minutes=60)

# 가정 : 셔틀에서 내려 입고 차를 받는 곳까지 걸어가는 시간
WALK_AFTER_SHUTTLE = timedelta(minutes=10)


# 출고와 입고 묶기
def find_chain(
    release: DriverJob, intake: DriverJob, rules: PlanningRules
) -> Chain | None:
    """
    묶을 수 있으면 시간을 계산하고, 없으면 None

    - 차를 넘긴 뒤 여유 시간을 두고 다음 장소로 이동
    - 다른 터미널이면 셔틀을 타고, 내린 뒤 걸어가는 시간도 더함
    - 대면 입고는 약속 시각까지 도착해야 하고, 비대면 입고는 약속 시각 이후면 가능
    - 근무 시간과 다른 일정은 확인하지 않음 (chain_fits가 확인)
    """

    if release.leg is not Leg.RELEASE or intake.leg is not Leg.INTAKE:
        return None

    # 1. 출고 차를 넘기는 시각
    start = possible_intervals(release, rules)[0].start
    handed_over_at = start + rules.travel(release.leg, release.terminal)

    # 2. 다음 차를 받을 곳에 도착하는 시각
    ready_at = handed_over_at + timedelta(minutes=rules.min_gap_minutes)
    if release.terminal is not intake.terminal:
        arrived_at = shuttle_arrival(release.terminal, ready_at)
        if arrived_at is None:
            return None
        ready_at = arrived_at + WALK_AFTER_SHUTTLE
    if ready_at > intake.scheduled_at and not intake.is_flexible:
        return None

    # 3. 입고 차를 받는 시각과 복귀 시각
    picked_up_at = max(ready_at, intake.scheduled_at)
    if picked_up_at - handed_over_at > MAX_AIRPORT_STAY:
        return None
    end = (
        picked_up_at
        + rules.duration(intake.leg, intake.terminal)
        - rules.travel(intake.leg, intake.terminal)
    )

    # 4. 비대면 입고는 회수 마감까지 복귀
    deadline = datetime.combine(
        intake.scheduled_at.astimezone(KST).date(),
        rules.contactless_intake_deadline,
        tzinfo=KST,
    )
    if intake.is_flexible and end > deadline:
        return None

    return Chain(release.key, intake.key, start, handed_over_at, picked_up_at, end)


# 묶은 일정이 다른 일정과 맞는지 확인
def chain_fits(
    chain: Chain,
    first: Terminal,  # 출고 터미널
    last: Terminal,  # 입고 터미널
    schedule: Sequence[ConfirmedAssignment],
    rules: PlanningRules,
    windows: Sequence[WorkWindow],  # 기사 근무 구간 (PlanningRules.job_windows)
) -> bool:
    """
    묶은 일정 전체가 기사 근무 구간 하나 안에 들고, 다른 일정과의 간격이 충분한지 확인

    - 차고지 출발부터 복귀까지가 근무 구간 하나 안에 모두 들어야 함 (복귀는 구간 종료 이하)
    - 차고지를 나서기 전과 돌아온 뒤에 다른 일정과의 간격이 충분해야 함
    """
    if not any(w.start <= chain.start and chain.end <= w.end for w in windows):
        return False
    return all(
        s.interval.end + rules.gap(s.terminal, first) <= chain.start
        or chain.end + rules.gap(last, s.terminal) <= s.interval.start
        for s in schedule
    )

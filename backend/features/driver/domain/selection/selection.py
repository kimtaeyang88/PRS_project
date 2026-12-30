"""
<에이전트 2 : 가능 기사 선별 규칙>

예약마다 갈 수 있는 기사를 선별
새로 배정하는 건끼리의 겹침은 아직 알 수 없으므로 배치 추천 단계에서 검사

1. JobCandidates
    - 예약 1건에 갈 수 있는 기사 목록
2. SelectionResult
    - 전체 선별 결과
3. WindowLike
    - 근무 구간 하나 (시작 이상 종료 미만, 시간대가 붙은 시각)
4. available_intervals
    - 기사 1명이 예약 1건을 처리할 수 있는 시간 구간
5. select_candidates
    - 가능 기사 선별
6. 내부 헬퍼
    - _in_shift : 출발 시각이 기사 근무 시간대(오전 / 오후 / 종일)에 맞는지 확인
    - _in_windows : 출발 시각이 기사 근무 구간 중 하나에 드는지 확인
    - _fits : 확정된 기존 일정들과 앞뒤 최소 간격이 충분한지 확인
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from ..driver import ConfirmedAssignment, DriverAvailability
from ..enums import Shift
from ..job import BusyInterval, DriverJob, JobKey
from ..rules import KST, PlanningRules
from ..service.schedule import possible_intervals


@dataclass(frozen=True)
class JobCandidates:
    """
    예약 1건에 갈 수 있는 기사 목록
    """

    job_key: JobKey  # 어떤 작업인지 (예약 + 입고 / 출고)
    driver_ids: tuple[str, ...]  # 갈 수 있는 기사 식별자


@dataclass(frozen=True)
class SelectionResult:
    """
    전체 선별 결과
    """

    candidates: tuple[JobCandidates, ...]  # 예약별 가능 기사
    available_count: int  # 출근 가능한 기사 수

    @property
    def unassignable_keys(self) -> tuple[JobKey, ...]:
        """
        가능한 기사가 없어 관리자가 직접 정해야 하는 작업
        """
        return tuple(c.job_key for c in self.candidates if not c.driver_ids)


class WindowLike(Protocol):
    """
    근무 구간 하나 (시작 이상 종료 미만)

    - 시각은 시간대가 붙은(aware) datetime
    - 공통 도메인이 agent별 구간 클래스를 가져오지 않도록 모양만 정의
    """

    @property
    def start(self) -> datetime: ...

    @property
    def end(self) -> datetime: ...


# 출발 시각 기준 근무 시간대 일치 여부 확인
def _in_shift(interval: BusyInterval, shift: Shift, rules: PlanningRules) -> bool:
    """
    한국 시간 기준 출발 시각이 근무 시간대에 드는지 확인 (복귀 시각은 보지 않음)
    """
    if shift is Shift.ALL_DAY:
        return True
    departure = interval.start.astimezone(KST).time()
    is_afternoon = departure >= rules.afternoon_starts_at
    return is_afternoon == (shift is Shift.AFTERNOON)


# 출발 시각 기준 근무 구간 포함 여부 확인
def _in_windows(interval: BusyInterval, windows: Sequence[WindowLike]) -> bool:
    """
    출발 시각이 근무 구간 중 하나에 드는지 확인 (구간 시작 이상 종료 미만, 복귀 시각은 보지 않음)
    """
    return any(w.start <= interval.start < w.end for w in windows)


# 확정 일정과의 앞뒤 최소 간격 확인
def _fits(
    job: DriverJob,
    interval: BusyInterval,
    confirmed: Sequence[ConfirmedAssignment],
    rules: PlanningRules,
) -> bool:
    """
    확정된 모든 일정과 앞뒤 간격이 충분한지 확인

    - 앞 확정 건 종료 + 터미널 간격 <= 새 건 출발
    - 또는 새 건 종료 + 터미널 간격 <= 뒤 확정 건 출발
    """
    return all(
        c.interval.end + rules.gap(c.terminal, job.terminal) <= interval.start
        or interval.end + rules.gap(job.terminal, c.terminal) <= c.interval.start
        for c in confirmed
    )


# 기사 1명이 예약 1건을 처리할 수 있는 시간 구하기
def available_intervals(
    job: DriverJob,
    shift: Shift,
    schedule: Sequence[ConfirmedAssignment],
    rules: PlanningRules,
    windows: Sequence[WindowLike] | None = None,
) -> list[BusyInterval]:
    """
    근무 시간과 기존 일정에 모두 맞는 시간 구간 (없으면 빈 목록)

    - 근무 구간(windows)이 있으면 출발 시각이 구간 중 하나에 드는지 확인 (shift는 보지 않음)
    - 근무 구간이 없거나 비어 있으면 근무 시간대(shift)로 확인
    - 비대면 입고는 후보 구간마다 출발 시각을 따로 확인
    """
    return [
        option
        for option in possible_intervals(job, rules)
        if (
            _in_windows(option, windows) if windows else _in_shift(option, shift, rules)
        )
        and _fits(job, option, schedule, rules)
    ]


# 예약별 가능 기사 선별
def select_candidates(
    jobs: Sequence[DriverJob],  # 배정할 예약
    drivers: Sequence[DriverAvailability],  # 기사 출근 정보
    rules: PlanningRules,  # 기준값
    confirmed: Sequence[ConfirmedAssignment] = (),  # 이미 확정된 배정
    excluded_driver_ids: Collection[str] = (),  # 제외할 기사 (당일 결원 등)
) -> SelectionResult:
    """
    출근 여부 → 근무 시간 → 확정 일정 순으로 확인해 가능 기사 선별

    - 기사 근무표에 근무 구간(work_windows)이 있으면 구간으로, 없으면 근무 시간대(shift)로 판정
    """
    # 1. 출근하는 기사만 남김
    working = [
        d for d in drivers if d.available and d.driver_id not in excluded_driver_ids
    ]

    # 2. 기사별 확정 일정 정리
    schedules = {
        d.driver_id: [c for c in confirmed if c.driver_id == d.driver_id]
        for d in working
    }

    # 3. 기사별 근무 구간 꺼내기
    # 공통 entity 병합 전 임시 방식: 공통 DriverAvailability에는 근무 구간이 없어 속성이 있을 때만 사용
    # (agent 2 근무표의 work_windows, 빈 값이면 None으로 두어 shift 판정)
    windows = {d.driver_id: getattr(d, "work_windows", None) or None for d in working}

    # 4. 예약마다 근무 시간과 일정 간격이 맞는 기사 선별
    candidates = []
    for job in jobs:
        driver_ids = tuple(
            d.driver_id
            for d in working
            if available_intervals(
                job, d.shift, schedules[d.driver_id], rules, windows[d.driver_id]
            )
        )
        candidates.append(JobCandidates(job.key, driver_ids))
    return SelectionResult(tuple(candidates), len(working))

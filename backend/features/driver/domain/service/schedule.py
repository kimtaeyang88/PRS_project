"""
<기사 점유 시간 계산>

예약마다 기사가 언제 출발하고 언제 복귀하는지 계산

1. peak_count
    - 같은 시각에 가장 많이 겹치는 구간 수 (동시 최대 필요 기사 수)
2. possible_intervals
    - 예약 1건을 처리할 수 있는 시간 구간 후보 목록
3. build_intervals
    - 전체 예약의 최종 점유 시간 구간 (고정 건 우선 -> 비대면 입고 빈 시간 배치)
4. 내부 헬퍼
    1) _departure : 출발 시각 계산 (비대면 출고 선행 시간 반영)
    2) place_flexible : 비대면 입고 1건을 가장 덜 겹치는 이른 구간에 배치
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from ..enums import Handover, Leg
from ..job import BusyInterval, DriverJob
from ..rules import PlanningRules


 # 비대면 입고 시간을 찾을 때 옮겨 보는 간격
_STEP = timedelta(minutes=5) 


# 동시 최대 겹침 수 구하기
def peak_count(
        intervals : Sequence[BusyInterval]
        ) -> int :
    """
    같은 시각에 가장 많이 겹치는 구간 수

    - 최대 겹침은 반드시 어느 한 구간의 시작 시각에서 발생
    - 빈 목록이면 0 반환
    """
    return max(
        (sum(i.start <= p.start < i.end for i in intervals) for p in intervals),
        default=0,
    )


# 출발 시각 구하기 (약속 시각 − 가는 시간)
def _departure(
        job : DriverJob,
        rules : PlanningRules) -> datetime :
    """
    도착해야 하는 시각에서 이동 시간을 뺀 출발 시각

    - 기본 : 약속 시각 - 편도 이동 시간
    - 비대면 출고 : 고객보다 먼저 주차해야 하므로 선행 시간 추가 차감
    """
    arrive_at = job.scheduled_at

    # 비대면 출고는 고객보다 먼저 도착해 주차
    if job.leg is Leg.RELEASE and job.handover is Handover.CONTACTLESS :
        arrive_at -= timedelta(
            minutes=rules.contactless_release_lead_minutes)

    return arrive_at - rules.travel(job.leg, job.terminal)


# 가능한 시간 구하기
def possible_intervals(
        job : DriverJob,
        rules : PlanningRules) -> list[BusyInterval] :
    
    """
    예약 1건을 처리할 수 있는 시간 구간 (비대면 입고만 여러 개)

    - 시각 고정 건 : 출발 시각 기준 구간 1개 반환
    - 비대면 입고 : 첫 구간 포함, 회수 마감 시각 이하까지 5분 간격 후보 생성
    """
    
    duration = rules.duration(job.leg, job.terminal)
    start = _departure(job, rules)
    options = [BusyInterval(job.reservation_id, start, start + duration)]

    # 시각이 정해진 건은 구간이 하나
    if not job.is_flexible :
        return options

    # 비대면 입고는 회수 마감까지 5분씩 옮기며 추가
    deadline = datetime.combine(
        job.scheduled_at.date(),
        rules.contactless_intake_deadline,
        tzinfo=job.scheduled_at.tzinfo,
    )
    start += _STEP
    while start + duration <= deadline :
        options.append(BusyInterval(job.reservation_id, start, start + duration))
        start += _STEP
    return options


# 비대면 입고를 가장 한가한 구간에 배치
def _place_flexible(
        job : DriverJob,
        placed : list[BusyInterval],
        rules : PlanningRules) -> BusyInterval :
    """
    다른 일정과 가장 덜 겹치는 가장 이른 구간 선택
    """

    def load(option : BusyInterval) -> int :
        """
        이 구간 안에서 동시에 겹치는 기존 일정의 최대 건수

        - 구간 시작 전부터 이어진 일정은 시작 시각을 option.start로 잘라 계산
        """
        overlapping = [
            i for i in placed if i.start < option.end and option.start < i.end
        ]
        # 구간 시작 전부터 이어진 일정은 구간 시작 시각부터 계산
        clipped = [replace(i, start=max(i.start, option.start)) for i in overlapping]
        return peak_count(clipped)

    return min(possible_intervals(job, rules), key=load)


# 전체 예약의 점유 시간 구간 생성
def build_intervals(
        jobs : Sequence[DriverJob],
        rules : PlanningRules) -> list[BusyInterval] :
    """
    전체 예약의 점유 시간 구간 (출발 시각, 예약 ID 순)

    1. 시각이 정해진 건을 먼저 배치
    2. 비대면 입고 건을 약속 시각 순으로 한가한 시간에 배치
    """
    placed : list[BusyInterval] = []

    # 1. 시각이 정해진 건을 먼저 배치
    for job in jobs :
        if not job.is_flexible :
            placed.extend(possible_intervals(job, rules))

    # 2. 비대면 입고를 한가한 시간에 배치
    for job in sorted(
        (j for j in jobs if j.is_flexible), key=lambda j : j.scheduled_at
    ) :
        placed.append(_place_flexible(job, placed, rules))

    return sorted(placed, key=lambda i : (i.start, i.reservation_id))

"""
<배치 추천 규칙>

- 가능 기사 선별이 추린 가능 기사 후보 중 예약마다 실제로 보낼 기사 1명과 시간 구간을 추천
- 관리자가 승인하기 전까지는 추천일 뿐이며 확정이 아님

1. RecommendedAssignment
    - 예약 1건의 추천 결과
2. AssignmentPlan
    - 전체 배정 추천표
3. recommend_assignments
    - 배치 추천
4. 배치 조정과 함께 쓰는 함수
    - placement_order : 고르기 어려운 작업부터 정렬
    - build_plan : 여유 시간을 계산해 추천표 완성
5. 기사를 고를 때 쓰는 함수 (domain/recommendation에서도 사용)
    - Choice : 기사 1명을 골랐을 때의 조건
    - gap_to_nearest : 가장 가까운 일정까지의 여유 시간
    - choose : 가장 알맞은 기사와 이유 선택
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..driver import ConfirmedAssignment, DriverAvailability
from ..enums import AssignReason
from ..job import BusyInterval, DriverJob, JobKey
from ..rules import PlanningRules
from .schedule import possible_intervals
from .selection import JobCandidates, available_intervals


@dataclass(frozen=True)
class RecommendedAssignment:
    """
    예약 1건의 추천 결과
    """

    assignment: ConfirmedAssignment  # 추천 기사, 터미널, 시간 (승인되면 그대로 확정)
    gap: timedelta | None  # 가장 가까운 일정까지의 여유 (다른 일정이 없으면 None)
    reason: AssignReason  # 추천 이유
    comment: str | None = None  # AI가 쓴 조정 사유 (없으면 None)


@dataclass(frozen=True)
class Chain:
    """
    기사 1명이 이어서 하는 출고 1건 + 입고 1건
    """

    release_key: JobKey  # 먼저 하는 출고
    intake_key: JobKey  # 이어서 하는 입고
    start: datetime  # 차고지 출발
    handed_over_at: datetime  # 출고 차를 넘긴 시각
    picked_up_at: datetime  # 입고 차를 받는 시각
    end: datetime  # 차고지 복귀

    @property
    def intervals(self) -> tuple[BusyInterval, BusyInterval]:
        """
        출고와 입고의 시간 (차를 넘긴 시각을 기준으로 나눔)
        """
        return (
            BusyInterval(self.release_key, self.start, self.handed_over_at),
            BusyInterval(self.intake_key, self.handed_over_at, self.end),
        )


@dataclass(frozen=True)
class AssignmentPlan:
    """
    전체 배정 추천표
    """

    recommendations: tuple[RecommendedAssignment, ...]  # 추천 결과 (출발 시각 순)
    unassigned_keys: tuple[JobKey, ...]  # 추천하지 못해 관리자가 정해야 하는 작업
    chains: tuple[Chain, ...] = ()  # 기사 1명이 이어서 하는 출고 + 입고


@dataclass(frozen=True)
class Choice:
    """
    기사 1명을 골랐을 때의 조건
    """

    driver_id: str  # 기사 식별자
    interval: BusyInterval  # 일할 시간
    job_count: int  # 이미 배정된 건수
    gap: timedelta  # 가장 가까운 일정까지의 여유


# 가장 가까운 일정까지의 여유 구하기
def gap_to_nearest(
    interval: BusyInterval, schedule: Sequence[ConfirmedAssignment]
) -> timedelta | None:
    """
    앞뒤 일정 중 더 가까운 쪽과의 여유 시간 (다른 일정이 없으면 None)
    """
    return min(
        (
            max(interval.start - s.interval.end, s.interval.start - interval.end)
            for s in schedule
        ),
        default=None,
    )


# 가장 알맞은 기사 고르기
def choose(choices: Sequence[Choice]) -> tuple[Choice, AssignReason]:
    """
    배정이 적은 기사 → 여유가 긴 기사 → 목록 순서로 선택
    """

    # 0. 갈 수 있는 사람이 1명뿐이면 바로 선택
    if len(choices) == 1:
        return choices[0], AssignReason.ONLY_CANDIDATE

    # 1. 배정이 가장 적은 기사
    fewest = min(c.job_count for c in choices)

    choices = [c for c in choices if c.job_count == fewest]
    if len(choices) == 1:
        return choices[0], AssignReason.FEWEST_JOBS

    # 2. 앞뒤 여유가 가장 긴 기사
    widest = max(c.gap for c in choices)
    choices = [c for c in choices if c.gap == widest]
    if len(choices) == 1:
        return choices[0], AssignReason.WIDEST_GAP

    # 3. 모두 같으면 목록에서 먼저 나온 기사
    return choices[0], AssignReason.LIST_ORDER


# 고르기 어려운 작업부터 정렬
def placement_order(
    jobs: Sequence[DriverJob],
    driver_ids: Mapping[JobKey, Sequence[str]],
    rules: PlanningRules,
) -> list[DriverJob]:
    """
    시각 고정 건 → 비대면 입고, 그 안에서는 가능 기사가 적은 건부터
    """
    return sorted(
        jobs,
        key=lambda j: (
            j.is_flexible,
            len(driver_ids[j.key]),
            possible_intervals(j, rules)[0].start,
            j.key,
        ),
    )


# 추천표 완성
def build_plan(
    picked: Sequence[tuple[ConfirmedAssignment, AssignReason, str | None]],
    schedules: Mapping[str, Sequence[ConfirmedAssignment]],
    unassigned: Sequence[JobKey],
) -> AssignmentPlan:
    """
    배정이 모두 끝난 뒤의 일정으로 여유 시간을 계산하고 출발 시각 순으로 정렬
    """
    recommendations = [
        RecommendedAssignment(
            assignment=a,
            gap=gap_to_nearest(
                a.interval, [s for s in schedules[a.driver_id] if s is not a]
            ),
            reason=reason,
            comment=comment,
        )
        for a, reason, comment in picked
    ]
    recommendations.sort(
        key=lambda r: (
            r.assignment.interval.start,
            r.assignment.interval.job_key,
        )
    )
    return AssignmentPlan(tuple(recommendations), tuple(unassigned))


# 배치 추천
def recommend_assignments(
    jobs: Sequence[DriverJob],  # 배정할 예약
    candidates: Sequence[JobCandidates],  # 가능 기사 선별이 고른 가능 기사
    drivers: Sequence[DriverAvailability],  # 기사 출근 정보
    rules: PlanningRules,  # 기준값
    confirmed: Sequence[ConfirmedAssignment] = (),  # 이미 확정된 배정
) -> AssignmentPlan:
    """
    고르기 어려운 예약부터 기사를 1명씩 추천

    - 순서 : 시각 고정 건 → 비대면 입고, 그 안에서는 가능 기사가 적은 건부터
    - 이번에 추천한 일정도 다음 예약을 고를 때 겹치는지 확인
    - 한 번 추천한 기사는 뒤에서 바꾸지 않으므로 남는 예약은 관리자가 조정
    """
    driver_ids = {c.job_key: c.driver_ids for c in candidates}
    shifts = {d.driver_id: d.shift for d in drivers}
    schedules = {
        d.driver_id: [c for c in confirmed if c.driver_id == d.driver_id]
        for d in drivers
    }

    # 1. 고르기 어려운 예약부터 정렬
    ordered = placement_order(jobs, driver_ids, rules)

    # 2. 예약마다 가장 알맞은 기사 추천
    picked: list[tuple[ConfirmedAssignment, AssignReason, str | None]] = []
    unassigned: list[JobKey] = []
    for job in ordered:
        choices = []
        for driver_id in driver_ids[job.key]:
            schedule = schedules[driver_id]
            options = available_intervals(job, shifts[driver_id], schedule, rules)
            if options:
                gap = gap_to_nearest(options[0], schedule)
                choices.append(
                    Choice(
                        driver_id=driver_id,
                        interval=options[0],
                        job_count=len(schedule),
                        gap=timedelta.max if gap is None else gap,
                    )
                )
        if not choices:
            unassigned.append(job.key)
            continue
        choice, reason = choose(choices)
        assignment = ConfirmedAssignment(
            choice.driver_id, job.terminal, choice.interval
        )
        schedules[choice.driver_id].append(assignment)
        picked.append((assignment, reason, None))

    # 3. 여유 시간을 계산해 추천표 완성
    return build_plan(picked, schedules, unassigned)

"""
<가능 기사 선별 규칙>

예약마다 갈 수 있는 기사를 선별
새로 배정하는 건끼리의 겹침은 아직 알 수 없으므로 배치 추천 단계에서 검사

1. JobCandidates
    - 예약 1건에 갈 수 있는 기사 목록
2. SelectionResult
    - 전체 선별 결과
3. available_intervals
    - 기사 1명이 예약 1건을 처리할 수 있는 시간 구간
4. select_candidates
    - 가능 기사 선별
5. 내부 헬퍼
    - _inside_window : 출발부터 복귀까지가 근무 구간 중 하나 안에 모두 드는지 확인
    - _fits : 확정된 기존 일정들과 앞뒤 최소 간격이 충분한지 확인
    (근무 구간은 PlanningRules.effective_windows: 기사의 구간, 없으면 shift 기준 시간)
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from ..driver import ConfirmedAssignment, DriverAvailability, WorkWindow
from ..job import BusyInterval, DriverJob, JobKey
from ..rules import PlanningRules
from .schedule import possible_intervals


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


# 출발~복귀 전체의 근무 구간 포함 여부 확인
def _inside_window(interval: BusyInterval, windows: Sequence[WorkWindow]) -> bool:
    """
    출발 시각부터 복귀 시각까지가 근무 구간 하나 안에 모두 드는지 확인 (구간 시작 이상, 복귀는 구간 종료 이하)
    """
    return any(w.start <= interval.start and interval.end <= w.end for w in windows)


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
    driver: DriverAvailability,
    schedule: Sequence[ConfirmedAssignment],
    rules: PlanningRules,
) -> list[BusyInterval]:
    """
    근무 시간과 기존 일정에 모두 맞는 시간 구간 (없으면 빈 목록)

    - 출발부터 복귀까지가 기사의 근무 구간(PlanningRules.job_windows) 중 하나 안에 모두 들어야 함
      (근무 구간이 비어 있으면 shift의 기준 시간이 구간 하나)
    - 비대면 입고는 후보 구간마다 따로 확인
    """
    windows = rules.job_windows(driver, job)
    return [
        option
        for option in possible_intervals(job, rules)
        if _inside_window(option, windows) and _fits(job, option, schedule, rules)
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

    - 근무 시간은 출발부터 복귀까지가 기사 근무 구간 하나 안에 모두 드는지로 판정
      (구간이 비어 있으면 shift의 기준 시간이 구간 하나)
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

    # 3. 예약마다 근무 시간과 일정 간격이 맞는 기사 선별
    candidates = []
    for job in jobs:
        driver_ids = tuple(
            d.driver_id
            for d in working
            if available_intervals(job, d, schedules[d.driver_id], rules)
        )
        candidates.append(JobCandidates(job.key, driver_ids))
    return SelectionResult(tuple(candidates), len(working))

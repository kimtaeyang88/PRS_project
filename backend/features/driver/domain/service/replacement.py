"""
<저장된 배정의 기사 변경 규칙>

1. find_replacements
    - 배정 1건에 대신 갈 수 있는 기사 찾기
2. find_all_replacements
    - 해제되지 않은 모든 배정에 대신 갈 수 있는 기사 찾기
3. replace_driver
    - 이전 배정을 해제하고 새 배정 만들기
"""

from collections.abc import Sequence

from ..assignment import Assignment
from ..driver import ConfirmedAssignment, DriverAvailability
from ..job import DriverJob
from ..rules import PlanningRules
from .adjustment import InvalidPlan
from .remaining import find_remaining_work
from .selection import available_intervals, select_candidates


# 대신 갈 수 있는 기사 찾기
def find_replacements(
    assignment: Assignment,
    jobs: Sequence[DriverJob],
    assignments: Sequence[Assignment],
    drivers: Sequence[DriverAvailability],
    rules: PlanningRules,
) -> tuple[str, ...]:
    """
    현재 기사를 뺀 가능 기사 (예약이 취소되었으면 빈 목록)
    """
    key = assignment.detail.interval.job_key
    target = [j for j in jobs if j.key == key]
    if not target:
        return ()
    others = [a for a in assignments if a != assignment]
    confirmed = find_remaining_work(jobs, others).confirmed
    selected = select_candidates(
        target,
        drivers,
        rules,
        confirmed,
        excluded_driver_ids={assignment.detail.driver_id},
    )
    return selected.candidates[0].driver_ids


# 모든 배정에 대신 갈 수 있는 기사 찾기
def find_all_replacements(
    jobs: Sequence[DriverJob],
    assignments: Sequence[Assignment],
    drivers: Sequence[DriverAvailability],
    rules: PlanningRules,
) -> dict[str, tuple[str, ...]]:
    """
    배정 번호별 가능 기사 (해제된 배정은 바꿀 수 없으므로 제외)
    """
    return {
        a.assignment_id: find_replacements(a, jobs, assignments, drivers, rules)
        for a in assignments
        if a.is_active
    }


# 기사 바꾸기
def replace_driver(
    assignment: Assignment,
    driver_id: str,
    new_assignment_id: str,
    assigned_by: str,  # 기사를 바꾸는 관리자를 받음
    jobs: Sequence[DriverJob],
    assignments: Sequence[Assignment],
    drivers: Sequence[DriverAvailability],
    rules: PlanningRules,
) -> Assignment:
    """
    이전 배정을 해제하고 새 기사의 배정 반환 (갈 수 없는 기사면 InvalidPlan 발생)

    - 새 배정에는 기사를 바꾼 관리자(assigned_by)를 기록하고, 이전 배정의 기록은 유지
    """
    if driver_id not in find_replacements(
        assignment, jobs, assignments, drivers, rules
    ):
        raise InvalidPlan(["이 시간에 갈 수 없는 기사입니다. 다른 기사를 골라 주세요"])

    key = assignment.detail.interval.job_key
    job = next(j for j in jobs if j.key == key)
    driver = next(d for d in drivers if d.driver_id == driver_id)
    schedule = [
        a.detail for a in assignments if a.is_active and a.detail.driver_id == driver_id
    ]

    # 공통 entity 병합 전 임시 방식: 근무 구간은 확장 근무표(work_windows)에만 있어 속성이 있을 때만 사용
    windows = getattr(driver, "work_windows", None) or None
    options = available_intervals(job, driver.shift, schedule, rules, windows)
    if not options:
        # 가능 기사 확인과 시간 계산이 어긋난 경우 (이전 배정은 해제하지 않음)
        raise InvalidPlan(["이 시간에 갈 수 없는 기사입니다. 다른 기사를 골라 주세요"])
    interval = options[0]
    assignment.release()
    return Assignment(
        new_assignment_id,
        ConfirmedAssignment(driver_id, job.terminal, interval),
        assigned_by,  # 새 배정에 변경한 관리자를 기록
    )

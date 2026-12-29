"""
<배치 조정과 확인 규칙>

AI나 관리자가 기사를 바꾼 추천표를 규칙으로 다시 확인

1. DriverChoice
    - 작업 1건에 보낼 기사 선택
2. InvalidPlan
    - 규칙에 맞지 않는 배정표 오류
3. change_drivers
    - 추천표의 기사를 바꾸고 시간을 다시 계산
4. check_plan
    - 승인 직전에 추천표가 여전히 유효한지 확인
"""

from collections.abc import Sequence
from dataclasses import dataclass

from ..driver import ConfirmedAssignment, DriverAvailability
from ..enums import AssignReason, Leg
from ..job import DriverJob, JobKey
from ..rules import PlanningRules
from .assignment import AssignmentPlan, build_plan, placement_order
from .selection import JobCandidates, available_intervals


@dataclass(frozen=True)
class DriverChoice:
    """
    작업 1건에 보낼 기사 선택
    """

    job_key: JobKey  # 어떤 작업인지 (예약 + 입고 / 출고)
    driver_id: str | None  # 보낼 기사 (None이면 배정하지 않음)
    comment: str | None = None  # 바꾼 이유


class InvalidPlan(Exception):
    """
    규칙에 맞지 않는 배정표 오류
    """

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__(" / ".join(problems))
        self.problems = tuple(problems)  # 맞지 않는 이유 목록


# 오류 문구에 쓰는 작업 이름
def _name(key: JobKey) -> str:
    return f"{key.reservation_id} {'입고' if key.leg is Leg.INTAKE else '출고'}"


# 추천표의 기사 바꾸기
def change_drivers(
    plan: AssignmentPlan,  # 현재 추천표
    choices: Sequence[DriverChoice],  # 바꿀 내용
    reason: AssignReason,  # 바꾼 주체 (AI / 관리자)
    jobs: Sequence[DriverJob],  # 배정할 작업
    candidates: Sequence[JobCandidates],  # 작업별 가능 기사
    drivers: Sequence[DriverAvailability],  # 기사 출근 정보
    rules: PlanningRules,  # 기준값
    confirmed: Sequence[ConfirmedAssignment],  # 이미 확정된 배정
) -> AssignmentPlan:
    """
    바꾼 기사로 시간을 다시 계산하고 하나라도 규칙에 어긋나면 InvalidPlan 발생

    - 바꾸지 않은 작업은 기존 기사와 추천 이유를 유지
    - 가능 기사 후보에 없는 기사는 선택할 수 없음
    """
    driver_ids = {c.job_key: c.driver_ids for c in candidates}
    shifts = {d.driver_id: d.shift for d in drivers}
    # 공통 entity 병합 전 임시 방식: 근무 구간은 확장 근무표(work_windows)에만 있어 속성이 있을 때만 사용
    windows = {d.driver_id: getattr(d, "work_windows", None) or None for d in drivers}
    schedules = {
        d.driver_id: [c for c in confirmed if c.driver_id == d.driver_id]
        for d in drivers
    }
    current = {r.assignment.interval.job_key: r for r in plan.recommendations}
    changes = {c.job_key: c for c in choices}

    # 1. 바꿀 작업이 올바른지 확인
    problems = [
        f"{_name(k)} : 배정할 작업 목록에 없음" for k in changes if k not in driver_ids
    ]
    if len(changes) != len(choices):
        problems.append("같은 작업의 기사를 두 번 선택함")

    # 2. 어려운 작업부터 바꾼 기사의 시간 확인
    picked = []
    unassigned = []
    for job in placement_order(jobs, driver_ids, rules):
        before = current.get(job.key)
        before_id = before.assignment.driver_id if before else None
        change = changes.get(job.key)
        driver_id = change.driver_id if change else before_id

        if driver_id is None:
            unassigned.append(job.key)
            continue
        if driver_id not in driver_ids[job.key]:
            problems.append(f"{_name(job.key)} : {driver_id} 기사는 가능 기사가 아님")
            continue

        options = available_intervals(
            job, shifts[driver_id], schedules[driver_id], rules, windows[driver_id]
        )
        if not options:
            problems.append(f"{_name(job.key)} : {driver_id} 기사의 다른 일정과 겹침")
            continue

        assignment = ConfirmedAssignment(driver_id, job.terminal, options[0])
        schedules[driver_id].append(assignment)
        if before and driver_id == before_id:
            picked.append((assignment, before.reason, before.comment))
        else:
            picked.append((assignment, reason, change.comment))

    if problems:
        raise InvalidPlan(problems)
    return build_plan(picked, schedules, unassigned)


# 승인 직전 확인
def check_plan(
    plan: AssignmentPlan,
    jobs: Sequence[DriverJob],
    drivers: Sequence[DriverAvailability],
    rules: PlanningRules,
    confirmed: Sequence[ConfirmedAssignment],
) -> None:
    """
    관리자가 본 추천표를 최신 예약, 근무표, 배정과 비교하고 맞지 않으면 InvalidPlan 발생
    """
    remaining = {j.key: j for j in jobs}
    working = {d.driver_id: d for d in drivers if d.available}
    planned = [r.assignment for r in plan.recommendations]

    problems = []
    for assignment in planned:
        key = assignment.interval.job_key
        job = remaining.get(key)
        driver = working.get(assignment.driver_id)
        if job is None:
            problems.append(f"{_name(key)} : 취소되었거나 이미 배정된 작업")
        elif driver is None:
            problems.append(
                f"{_name(key)} : {assignment.driver_id} 기사가 출근하지 않음"
            )
        else:
            others = [
                a
                for a in (*confirmed, *planned)
                if a is not assignment and a.driver_id == driver.driver_id
            ]
            # 공통 entity 병합 전 임시 방식: 근무 구간 속성이 있을 때만 사용
            windows = getattr(driver, "work_windows", None) or None
            options = available_intervals(job, driver.shift, others, rules, windows)
            if assignment.terminal is not job.terminal or (
                assignment.interval not in options
            ):
                problems.append(
                    f"{_name(key)} : 예약이나 기사 일정이 바뀌어 시간이 맞지 않음"
                )

    if problems:
        raise InvalidPlan(problems)

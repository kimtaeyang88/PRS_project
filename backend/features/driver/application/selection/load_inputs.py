"""
<가능 기사 선별 입력 준비>

저장소에서 하루치 선별 입력(작업, 근무표, 확정 일정, 제외 기사)을 모음

1. SelectionInputs
    - select_candidates에 그대로 넘길 입력 묶음
2. load_selection_inputs
    - 저장소 3곳에서 가맹점 / 날짜의 입력을 읽어 SelectionInputs로 만듦
3. _absent_if_no_windows
    - 출근 가능인데 근무 구간이 없는 근무표는 결근으로 바꿈
4. _active_confirmed
    - 근무일 전날 / 당일 / 다음날 배정에서 해제되지 않은 확정 일정을 모음
"""

from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import date, timedelta

from features.driver.domain.driver import ConfirmedAssignment, DriverAvailability
from features.driver.domain.job import DriverJob
from features.driver.domain.ports import (
    AssignmentRepository,
    DriverJobRepository,
    DriverRepository,
)
from features.driver.domain.selection.availability import Agent2Availability


@dataclass(frozen=True)
class SelectionInputs:
    """
    select_candidates에 넘길 하루치 입력
    """

    jobs: tuple[DriverJob, ...]  # 배정할 작업
    availability: tuple[DriverAvailability, ...]  # 기사 근무표 (행이 없는 기사는 결근)
    confirmed: tuple[ConfirmedAssignment, ...]  # 이미 확정된 일정 (해제된 배정 제외)
    excluded_driver_ids: frozenset[str]  # 제외할 기사 (당일 결원)


def _absent_if_no_windows(row: DriverAvailability) -> DriverAvailability:
    """
    출근 가능인데 근무 구간이 0개면 결근으로 바꿈 (그 밖의 근무표는 그대로)
    """
    if isinstance(row, Agent2Availability) and row.available and not row.work_windows:
        return replace(row, available=False)
    return row


async def _active_confirmed(
    assignments: AssignmentRepository, company_id: str, work_date: date
) -> tuple[ConfirmedAssignment, ...]:
    """
    근무일 전날 / 당일 / 다음날에 저장된 배정 중 해제되지 않은 것의 확정 일정

    일정이 자정을 넘을 수 있어서 배정이 저장된 날짜(work_date 기준)와 실제 점유 시각의 날짜가 다를 수 있음
    예) 전날 근무일의 23:40~00:30 배정이 있는 기사는 당일 00:20 약속(출발 23:55) 작업에 갈 수 없음
    그래서 3일치를 읽고 같은 배정(assignment_id)은 한 번만 넣음
    """
    seen: set[str] = set()
    confirmed = []
    for day in (
        work_date - timedelta(days=1),
        work_date,
        work_date + timedelta(days=1),
    ):
        for saved in await assignments.list_by_date(company_id, day):
            if saved.is_active and saved.assignment_id not in seen:
                seen.add(saved.assignment_id)
                confirmed.append(saved.detail)
    return tuple(confirmed)


async def load_selection_inputs(
    drivers: DriverRepository,
    assignments: AssignmentRepository,
    jobs: DriverJobRepository,
    company_id: str,
    work_date: date,
    excluded: Collection[str] = (),
) -> SelectionInputs:
    """
    가맹점의 해당 날짜 선별 입력 조회

    - 근무표는 저장소 값 그대로 (행이 없는 기사는 목록에 없으므로 후보가 되지 않음)
    - 단, 출근 가능인데 근무 구간이 없는 근무표(Agent2Availability)는 결근으로 바꿔 넘김
    - 확정 일정은 해제된 배정을 뺀 대기 / 완료 배정만 (자정을 넘는 일정 때문에 전날 / 다음날 배정도 포함)
    """
    day_jobs = await jobs.list_jobs(company_id, work_date)
    availability = await drivers.list_availability(company_id, work_date)
    confirmed = await _active_confirmed(assignments, company_id, work_date)

    return SelectionInputs(
        jobs=tuple(day_jobs),
        availability=tuple(_absent_if_no_windows(a) for a in availability),
        confirmed=confirmed,
        excluded_driver_ids=frozenset(excluded),
    )

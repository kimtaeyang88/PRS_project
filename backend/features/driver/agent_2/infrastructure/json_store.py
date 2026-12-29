"""
<agent 2 JSON 저장소>

테이블 모양 JSON 파일 묶음(폴더 1개)을 읽어 기사 / 배정 / 작업 저장소 역할을 한다
DB가 붙기 전까지 로컬 더미 데이터로 선별을 돌려 보기 위한 임시 구현
쓰기는 메모리에만 반영하고 파일은 바꾸지 않음

폴더 안 파일 (행 = 객체)
    - drivers.json (필수) : id, company_id, name, phone
    - driver_availability.json (필수) : driver_id, company_id, work_date, available, shift, work_windows
        work_windows : [{start, end}] 시간대 오프셋 포함 ISO 시각 (없으면 빈 목록, 겹치거나 맞닿은 구간은 병합)
    - driver_jobs.json (필수) : reservation_id, company_id, work_date, leg, terminal, scheduled_at, handover
    - assignments.json (선택, 없으면 빈 테이블) : id, company_id, work_date, driver_id, reservation_id, leg, terminal, start, end, status, assigned_by

1. JsonStore
    - DriverRepository + AssignmentRepository + DriverJobRepository 구현
    - 읽기 : 가맹점 / 날짜 열로 거르고 행을 entity로 변환
    - 오류 : 필수 파일 없음 FileNotFoundError, 시각 오프셋 없음 / 근무 구간 시작일이 work_date와 다름 / 값 오류 ValueError
2. 내부 헬퍼
    - _read_table : 파일 1개를 행 목록으로 읽음
    - _need / _time / _windows : 열 값 꺼내기, 시각 변환, 근무 구간 변환
    - _driver / _availability / _job / _assignment : 행 → entity
    - _driver_row / _availability_row / _assignment_row : entity → 행 (메모리 쓰기용)
"""

import json
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path

from features.driver.agent_2.domain.availability import (
    merge_windows,
    validate_work_date,
)
from features.driver.agent_2.domain.entities import (
    Agent2Availability,
    Assignment,
    AssignmentStatus,
    BusyInterval,
    ConfirmedAssignment,
    Driver,
    DriverAvailability,
    DriverJob,
    Handover,
    JobKey,
    Leg,
    Shift,
    Terminal,
    WorkWindow,
)
from features.driver.domain.assignment import AssignmentConflict

Row = dict[str, object]


def _read_table(path: Path, required: bool) -> list[Row]:
    """
    JSON 파일 1개를 행 목록으로 읽음 (필수 파일이 없으면 FileNotFoundError, 선택 파일은 빈 목록)
    """
    if not path.exists():
        if required:
            raise FileNotFoundError(f"필수 파일이 없습니다: {path}")
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"행 목록(JSON 배열)이 아닙니다: {path}")
    return rows


def _need(row: Row, column: str):
    """
    행에서 필수 열 값을 꺼냄 (없으면 ValueError)
    """
    if column not in row:
        raise ValueError(f"필수 열이 없습니다: {column} ({row})")
    return row[column]


def _time(value: object) -> datetime:
    """
    시간대 오프셋이 있는 ISO 시각으로 변환 (오프셋이 없으면 ValueError)
    """
    if not isinstance(value, str):
        raise ValueError(f"시각이 문자열이 아닙니다: {value!r}")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"시간대 오프셋이 없는 시각입니다: {value}")
    return parsed


def _windows(value: object, work_date: date) -> tuple[WorkWindow, ...]:
    """
    work_windows 열([{start, end}])을 검증한 뒤 병합한 근무 구간으로 변환 (열이 없으면 빈 튜플)
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(f"work_windows는 목록이어야 합니다: {value!r}")
    windows = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError(f"근무 구간이 객체가 아닙니다: {item!r}")
        windows.append(
            WorkWindow(_time(_need(item, "start")), _time(_need(item, "end")))
        )
    validate_work_date(windows, work_date)
    return merge_windows(windows)


def _driver(row: Row) -> Driver:
    return Driver(
        driver_id=str(_need(row, "id")),
        name=str(_need(row, "name")),
        phone=str(row.get("phone") or ""),
    )


def _availability(row: Row) -> Agent2Availability:
    available = _need(row, "available")
    if not isinstance(available, bool):
        raise ValueError(f"available는 true / false여야 합니다: {available!r}")
    work_date = date.fromisoformat(str(_need(row, "work_date")))
    return Agent2Availability(
        driver_id=str(_need(row, "driver_id")),
        available=available,
        shift=Shift(row.get("shift", Shift.ALL_DAY)),
        work_windows=_windows(row.get("work_windows"), work_date),
    )


def _job(row: Row) -> DriverJob:
    return DriverJob(
        reservation_id=str(_need(row, "reservation_id")),
        leg=Leg(_need(row, "leg")),
        terminal=Terminal(_need(row, "terminal")),
        scheduled_at=_time(_need(row, "scheduled_at")),
        handover=Handover(row.get("handover", Handover.FACE_TO_FACE)),
    )


def _assignment(row: Row) -> Assignment:
    key = JobKey(str(_need(row, "reservation_id")), Leg(_need(row, "leg")))
    interval = BusyInterval(key, _time(_need(row, "start")), _time(_need(row, "end")))
    detail = ConfirmedAssignment(
        str(_need(row, "driver_id")), Terminal(_need(row, "terminal")), interval
    )
    return Assignment(
        assignment_id=str(_need(row, "id")),
        detail=detail,
        assigned_by=str(_need(row, "assigned_by")),
        status=AssignmentStatus(row.get("status", AssignmentStatus.PENDING)),
    )


def _driver_row(company_id: str, driver: Driver) -> Row:
    return {
        "id": driver.driver_id,
        "company_id": company_id,
        "name": driver.name,
        "phone": driver.phone,
    }


def _availability_row(
    company_id: str, work_date: date, availability: DriverAvailability
) -> Row:
    windows = getattr(availability, "work_windows", ())
    return {
        "driver_id": availability.driver_id,
        "company_id": company_id,
        "work_date": work_date.isoformat(),
        "available": availability.available,
        "shift": availability.shift.value,
        "work_windows": [
            {"start": w.start.isoformat(), "end": w.end.isoformat()} for w in windows
        ],
    }


def _assignment_row(company_id: str, work_date: date, assignment: Assignment) -> Row:
    detail = assignment.detail
    return {
        "id": assignment.assignment_id,
        "company_id": company_id,
        "work_date": work_date.isoformat(),
        "driver_id": detail.driver_id,
        "reservation_id": detail.interval.job_key.reservation_id,
        "leg": detail.interval.job_key.leg.value,
        "terminal": detail.terminal.value,
        "start": detail.interval.start.isoformat(),
        "end": detail.interval.end.isoformat(),
        "status": assignment.status.value,
        "assigned_by": assignment.assigned_by,
    }


def _of(rows: Sequence[Row], company_id: str, work_date: date | None = None):
    """
    가맹점(과 날짜)이 맞는 행만 순서대로 고름
    """
    return [
        r
        for r in rows
        if r.get("company_id") == company_id
        and (work_date is None or r.get("work_date") == work_date.isoformat())
    ]


class JsonStore:
    """
    테이블 모양 JSON 폴더로 만든 임시 저장소 (쓰기는 메모리에만 반영)
    """

    def __init__(self, folder: str | Path) -> None:
        root = Path(folder)
        self._drivers = _read_table(root / "drivers.json", required=True)
        self._availability = _read_table(root / "driver_availability.json", True)
        self._jobs = _read_table(root / "driver_jobs.json", required=True)
        self._assignments = _read_table(root / "assignments.json", required=False)

    # ---- DriverRepository
    async def list_drivers(self, company_id: str) -> list[Driver]:
        return [_driver(r) for r in _of(self._drivers, company_id)]

    async def add_drivers(self, company_id: str, drivers: Sequence[Driver]) -> None:
        known = {r["id"] for r in _of(self._drivers, company_id)}
        for driver in drivers:
            if driver.driver_id not in known:
                known.add(driver.driver_id)
                self._drivers.append(_driver_row(company_id, driver))

    async def list_availability(
        self, company_id: str, work_date: date
    ) -> list[DriverAvailability]:
        return [
            _availability(r) for r in _of(self._availability, company_id, work_date)
        ]

    async def save_availability(
        self,
        company_id: str,
        work_date: date,
        availability: Sequence[DriverAvailability],
    ) -> None:
        rows = [_availability_row(company_id, work_date, a) for a in availability]
        replaced = {id(r) for r in _of(self._availability, company_id, work_date)}
        keep = [r for r in self._availability if id(r) not in replaced]
        self._availability[:] = keep + rows

    # ---- AssignmentRepository
    async def list_by_date(self, company_id: str, work_date: date) -> list[Assignment]:
        return [_assignment(r) for r in _of(self._assignments, company_id, work_date)]

    async def save_all(
        self, company_id: str, work_date: date, assignments: Sequence[Assignment]
    ) -> None:
        batch = {a.assignment_id: a for a in assignments}
        merged = {
            a.assignment_id: a for a in await self.list_by_date(company_id, work_date)
        }
        merged.update(batch)

        # 하나라도 충돌하면 아무것도 저장하지 않도록 반영 전에 모두 검사
        for new in batch.values():
            if not new.is_active:
                continue
            key = new.detail.interval.job_key
            if any(
                other.is_active
                and other.assignment_id != new.assignment_id
                and other.detail.interval.job_key == key
                for other in merged.values()
            ):
                raise AssignmentConflict(
                    f"이미 배정된 작업입니다: {key.reservation_id} {key.leg}"
                )

        for new in batch.values():
            row = _assignment_row(company_id, work_date, new)
            for i, old in enumerate(self._assignments):
                if (
                    old.get("company_id") == company_id
                    and old.get("id") == new.assignment_id
                ):
                    self._assignments[i] = row
                    break
            else:
                self._assignments.append(row)

    # ---- DriverJobRepository
    async def list_jobs(self, company_id: str, work_date: date) -> list[DriverJob]:
        return [_job(r) for r in _of(self._jobs, company_id, work_date)]

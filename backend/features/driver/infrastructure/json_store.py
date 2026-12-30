"""
<JSON 저장소 (가능 기사 선별 로컬 확인용)>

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
    - 오류 : 필수 파일 없음 FileNotFoundError (메시지에는 경로 없이 파일 이름만), 시각 오프셋 없음 / 근무 구간 시작일이 work_date와 다름 / 값 오류 ValueError
    - 검사 : 만들 때 모든 테이블의 company_id는 문자열, work_date는 YYYY-MM-DD 문자열이어야 하고
        근무표 / 배정의 기사는 같은 가맹점의 drivers.json 행에 있어야 함 (어기면 ValueError, 조용히 빠지는 행을 막음)
        같은 (company_id, work_date, driver_id)의 근무표 행, 같은 (company_id, work_date, reservation_id, leg)의 작업 행이
        두 번 이상이면 ValueError (선별 결과에 같은 작업·기사가 중복되는 것을 막음)
        메모리 쓰기(save_availability, save_all)도 같은 가맹점에 등록된 기사만 받음
        save_availability는 다시 읽을 수 없는 근무표도 거부 (근무 구간 시작일이 work_date와 다름 / 같은 기사 두 번 /
        출근 가능인데 근무 구간이 없는 일반 DriverAvailability, 결근 행은 허용)
        같은 (company_id, id)의 기사 행이 두 번 이상이면 ValueError, 배정의 end가 start보다 늦지 않아도 ValueError (읽을 때와 save_all 모두)
    - 오류 메시지에는 파일 이름, 열 이름, 행 식별자(id / driver_id / reservation_id)만 담고 행의 다른 값(이름, 전화번호 등)은 담지 않음
2. 내부 헬퍼
    - _read_table : 파일 1개를 행 목록으로 읽음
    - _where : 오류 메시지용 위치 문구 (파일 이름 + 행 식별자)
    - _of : 가맹점(과 날짜)이 맞는 행만 순서대로 고름
    - _is_iso_date : YYYY-MM-DD 형식의 실제 날짜 문자열인지 확인
    - _need / _enum / _time / _windows : 열 값 꺼내기, enum 변환, 시각 변환, 근무 구간 변환
    - _check_tables / _check_driver_ids / _check_unique : 읽은 테이블의 열 형식 / 기사 존재 / 중복 행 검사
    - _check_savable : 저장하려는 근무표를 다시 읽을 수 있는지 검사 (근무 구간 시작일, 구간 없는 출근 가능 일반 근무표)
    - _check_span / _check_assignment_span : 확정 구간의 종료가 시작보다 늦은지 검사 (읽은 배정 행 / 저장하는 배정)
    - _driver / _availability / _job / _assignment : 행 → entity
    - _driver_row / _availability_row / _assignment_row : entity → 행 (메모리 쓰기용)
"""

import json
from collections.abc import Sequence
from datetime import date, datetime
from enum import Enum
from pathlib import Path

from features.driver.domain.assignment import Assignment, AssignmentConflict
from features.driver.domain.driver import (
    ConfirmedAssignment,
    Driver,
    DriverAvailability,
)
from features.driver.domain.enums import (
    AssignmentStatus,
    Handover,
    Leg,
    Shift,
    Terminal,
)
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.selection.availability import (
    Agent2Availability,
    WorkWindow,
    merge_windows,
    validate_work_date,
)

Row = dict[str, object]

DRIVERS_FILE = "drivers.json"
AVAILABILITY_FILE = "driver_availability.json"
JOBS_FILE = "driver_jobs.json"
ASSIGNMENTS_FILE = "assignments.json"
ROW_ID_COLUMNS = (
    "id",
    "driver_id",
    "reservation_id",
)  # 오류 메시지에 쓸 수 있는 행 식별 열


def _read_table(path: Path, required: bool) -> list[Row]:
    """
    JSON 파일 1개를 행 목록으로 읽음 (필수 파일이 없으면 FileNotFoundError, 선택 파일은 빈 목록)
    """
    if not path.exists():
        if required:
            raise FileNotFoundError(f"필수 파일이 없습니다: {path.name}")
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(
            f"JSON 형식이 잘못되었습니다: {path.name} (줄 {error.lineno}, 열 {error.colno})"
        ) from None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"행 목록(JSON 배열)이 아닙니다: {path.name}")
    return rows


def _where(table: str, row: Row) -> str:
    """
    오류 메시지용 위치 문구 (파일 이름 + 있으면 행 식별자만, 행의 다른 값은 담지 않음)
    """
    for column in ROW_ID_COLUMNS:
        value = row.get(column)
        if isinstance(value, str | int) and not isinstance(value, bool):
            return f"{table} 행 {column}={value}"
    return table


def _need(row: Row, column: str, where: str):
    """
    행에서 필수 열 값을 꺼냄 (없으면 ValueError, 메시지에는 위치와 열 이름만)
    """
    if column not in row:
        raise ValueError(f"{where}: 필수 열이 없습니다: {column}")
    return row[column]


def _enum[E: Enum](kind: type[E], value: object, where: str, column: str) -> E:
    """
    열 값을 enum으로 변환 (알 수 없는 값이면 ValueError, 메시지에는 값을 담지 않음)
    """
    try:
        return kind(value)
    except ValueError:
        raise ValueError(f"{where}: {column} 값이 올바르지 않습니다") from None


def _time(value: object, where: str, column: str) -> datetime:
    """
    시간대 오프셋이 있는 ISO 시각으로 변환 (오프셋이 없으면 ValueError, 메시지에는 값을 담지 않음)
    """
    if not isinstance(value, str):
        raise ValueError(f"{where}: {column}이 문자열 시각이 아닙니다")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{where}: {column}의 시각 형식이 잘못되었습니다") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{where}: {column}에 시간대 오프셋이 없습니다")
    return parsed


def _windows(value: object, work_date: date, where: str) -> tuple[WorkWindow, ...]:
    """
    work_windows 열([{start, end}])을 검증한 뒤 병합한 근무 구간으로 변환 (열이 없으면 빈 튜플)
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(f"{where}: work_windows는 목록이어야 합니다")
    windows = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError(f"{where}: work_windows의 구간이 객체가 아닙니다")
        start = _time(_need(item, "start", where), where, "work_windows.start")
        end = _time(_need(item, "end", where), where, "work_windows.end")
        try:
            windows.append(WorkWindow(start, end))
        except ValueError as error:
            raise ValueError(f"{where}: work_windows: {error}") from None
    try:
        validate_work_date(windows, work_date)
    except ValueError as error:
        raise ValueError(f"{where}: work_windows: {error}") from None
    return merge_windows(windows)


def _driver(row: Row) -> Driver:
    where = _where(DRIVERS_FILE, row)
    return Driver(
        driver_id=str(_need(row, "id", where)),
        name=str(_need(row, "name", where)),
        phone=str(row.get("phone") or ""),
    )


def _availability(row: Row) -> Agent2Availability:
    where = _where(AVAILABILITY_FILE, row)
    available = _need(row, "available", where)
    if not isinstance(available, bool):
        raise ValueError(f"{where}: available는 true / false여야 합니다")
    work_date = date.fromisoformat(str(_need(row, "work_date", where)))
    return Agent2Availability(
        driver_id=str(_need(row, "driver_id", where)),
        available=available,
        shift=_enum(Shift, row.get("shift", Shift.ALL_DAY), where, "shift"),
        work_windows=_windows(row.get("work_windows"), work_date, where),
    )


def _job(row: Row) -> DriverJob:
    where = _where(JOBS_FILE, row)
    return DriverJob(
        reservation_id=str(_need(row, "reservation_id", where)),
        leg=_enum(Leg, _need(row, "leg", where), where, "leg"),
        terminal=_enum(Terminal, _need(row, "terminal", where), where, "terminal"),
        scheduled_at=_time(_need(row, "scheduled_at", where), where, "scheduled_at"),
        handover=_enum(
            Handover, row.get("handover", Handover.FACE_TO_FACE), where, "handover"
        ),
    )


def _assignment(row: Row) -> Assignment:
    where = _where(ASSIGNMENTS_FILE, row)
    leg = _enum(Leg, _need(row, "leg", where), where, "leg")
    key = JobKey(str(_need(row, "reservation_id", where)), leg)
    interval = BusyInterval(
        key,
        _time(_need(row, "start", where), where, "start"),
        _time(_need(row, "end", where), where, "end"),
    )
    detail = ConfirmedAssignment(
        str(_need(row, "driver_id", where)),
        _enum(Terminal, _need(row, "terminal", where), where, "terminal"),
        interval,
    )
    return Assignment(
        assignment_id=str(_need(row, "id", where)),
        detail=detail,
        assigned_by=str(_need(row, "assigned_by", where)),
        status=_enum(
            AssignmentStatus,
            row.get("status", AssignmentStatus.PENDING),
            where,
            "status",
        ),
    )


def _check_savable(
    availability: DriverAvailability, work_date: date, where: str
) -> None:
    """
    저장하려는 근무표가 다시 읽을 수 있는 값인지 확인 (아니면 ValueError, 메시지에는 위치와 사유만)

    - work_windows가 있으면 구간 시작일이 work_date와 같아야 함 (읽을 때와 같은 검사)
    - work_windows가 없는 일반 DriverAvailability는 결근이어야 함
    """
    # 공통 entity 병합 전 임시 방식: 공통 DriverAvailability에는 근무 구간이 없어 속성이 있을 때만 사용
    windows = getattr(availability, "work_windows", None)
    if windows is None:
        if availability.available:
            raise ValueError(
                f"{where}: 출근 가능한 근무표에는 근무 구간(work_windows)이 필요합니다"
            )
        return
    try:
        validate_work_date(windows, work_date)
    except ValueError as error:
        raise ValueError(f"{where}: work_windows: {error}") from None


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


def _is_iso_date(value: object) -> bool:
    """
    YYYY-MM-DD 형식의 실제 날짜 문자열인지 확인 ("2027-1-5" 같은 표기는 거부)
    """
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _check_tables(
    drivers: Sequence[Row],
    availability: Sequence[Row],
    jobs: Sequence[Row],
    assignments: Sequence[Row],
) -> None:
    """
    읽은 테이블의 열 형식과 기사 존재를 검사 (어기면 ValueError)

    - 모든 테이블 : company_id는 문자열
    - 근무표 / 작업 / 배정 : work_date는 YYYY-MM-DD 문자열
    - 근무표 / 배정 : driver_id는 같은 company_id의 drivers.json 행에 있어야 함
    - 배정 : end는 start보다 늦어야 함 (start / end가 읽히는 행만 확인, 나머지는 읽을 때 오류)
    - 기사 : (company_id, id)가 같은 행이 두 번이면 안 됨
    - 근무표 : (company_id, work_date, driver_id)가 같은 행이 두 번이면 안 됨
    - 작업 : (company_id, work_date, reservation_id, leg)가 같은 행이 두 번이면 안 됨
    """
    tables = (
        (DRIVERS_FILE, drivers, False),
        (AVAILABILITY_FILE, availability, True),
        (JOBS_FILE, jobs, True),
        (ASSIGNMENTS_FILE, assignments, True),
    )
    for table, rows, dated in tables:
        for row in rows:
            where = _where(table, row)
            if not isinstance(_need(row, "company_id", where), str):
                raise ValueError(f"{where}: company_id는 문자열이어야 합니다")
            if dated and not _is_iso_date(_need(row, "work_date", where)):
                raise ValueError(
                    f"{where}: work_date는 YYYY-MM-DD 형식의 날짜 문자열이어야 합니다"
                )
    for row in drivers:
        _need(row, "id", _where(DRIVERS_FILE, row))
    for table, rows in (
        (AVAILABILITY_FILE, availability),
        (ASSIGNMENTS_FILE, assignments),
    ):
        for row in rows:
            where = _where(table, row)
            driver_id = _need(row, "driver_id", where)
            _check_driver_ids(drivers, str(row["company_id"]), [driver_id], where)
    for row in assignments:
        _check_assignment_span(row)
    _check_unique(DRIVERS_FILE, drivers, ("id",), dated=False)
    _check_unique(AVAILABILITY_FILE, availability, ("driver_id",))
    _check_unique(JOBS_FILE, jobs, ("reservation_id", "leg"))


def _check_span(start: datetime, end: datetime, where: str) -> None:
    """
    확정 구간의 종료가 시작보다 늦은지 확인 (같거나 빠르면 ValueError, 메시지에는 위치만)
    """
    if end <= start:
        raise ValueError(f"{where}: 종료 시각이 시작 시각보다 늦어야 합니다")


def _check_assignment_span(row: Row) -> None:
    """
    배정 행의 start / end가 읽히면 종료가 시작보다 늦은지 확인
    (열이 없거나 시각 형식이 틀린 행은 건너뜀 — 그 행은 읽을 때 해당 오류로 알림)
    """
    where = _where(ASSIGNMENTS_FILE, row)
    try:
        start = _time(row.get("start"), where, "start")
        end = _time(row.get("end"), where, "end")
    except ValueError:
        return
    _check_span(start, end, where)


def _check_unique(
    table: str, rows: Sequence[Row], columns: Sequence[str], dated: bool = True
) -> None:
    """
    (company_id, [work_date,] *columns)가 같은 행이 두 번 있으면 ValueError

    - dated가 False면 work_date는 키에 넣지 않음 (drivers.json에는 날짜 열이 없음)
    - 키 열 값이 없는 행은 건너뜀 (그 행은 읽을 때 필수 열 오류로 알림)
    - 메시지에는 파일 이름과 키 열 이름 / 값만 담음 (행의 다른 값은 담지 않음)
    """
    names = ("company_id", *(("work_date",) if dated else ()), *columns)
    seen: set[tuple[str, ...]] = set()
    for row in rows:
        values = [row.get(c) for c in names]
        if any(not isinstance(v, str | int) or isinstance(v, bool) for v in values):
            continue
        key = tuple(str(v) for v in values)
        if key in seen:
            keys = ", ".join(f"{n}={v}" for n, v in zip(names, key, strict=True))
            raise ValueError(f"{_where(table, row)}: 같은 행이 두 번 있습니다 ({keys})")
        seen.add(key)


def _check_driver_ids(
    drivers: Sequence[Row],
    company_id: str,
    driver_ids: Sequence[object],
    where: str,
) -> None:
    """
    기사 식별자가 모두 해당 가맹점의 drivers 행에 있는지 확인 (없으면 ValueError)
    """
    known = {str(r["id"]) for r in _of(drivers, company_id) if "id" in r}
    for driver_id in driver_ids:
        if str(driver_id) not in known:
            raise ValueError(
                f"{where}: driver_id={driver_id}가 가맹점 {company_id}의 "
                f"{DRIVERS_FILE}에 없습니다"
            )


class JsonStore:
    """
    테이블 모양 JSON 폴더로 만든 임시 저장소 (쓰기는 메모리에만 반영)
    """

    def __init__(self, folder: str | Path) -> None:
        root = Path(folder)
        self._drivers = _read_table(root / DRIVERS_FILE, required=True)
        self._availability = _read_table(root / AVAILABILITY_FILE, True)
        self._jobs = _read_table(root / JOBS_FILE, required=True)
        self._assignments = _read_table(root / ASSIGNMENTS_FILE, required=False)
        _check_tables(self._drivers, self._availability, self._jobs, self._assignments)

    # ---- DriverRepository
    async def list_drivers(self, company_id: str) -> list[Driver]:
        return [_driver(r) for r in _of(self._drivers, company_id)]

    async def add_drivers(self, company_id: str, drivers: Sequence[Driver]) -> None:
        # 파일의 id는 정수일 수 있어 문자열로 맞춰 비교 (읽을 때도 str로 바꿈)
        known = {str(r["id"]) for r in _of(self._drivers, company_id)}
        for driver in drivers:
            if str(driver.driver_id) not in known:
                known.add(str(driver.driver_id))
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
        """
        그날 근무표를 통째로 교체 (메모리에만 반영, 하나라도 거부되면 아무것도 바꾸지 않음)

        읽어서 다시 같은 근무표가 되도록, 읽을 수 없는 데이터는 ValueError로 거부
        - 가맹점에 등록되지 않은 기사
        - 같은 기사가 두 번 (읽을 때 거부하는 중복 행이 됨)
        - 근무 구간 시작의 한국 날짜가 work_date와 다른 근무표
        - 출근 가능(available)인데 근무 구간이 없는 일반 DriverAvailability
          (work_windows가 없는 객체를 구간 없이 저장하면 다시 읽을 때 결근이 되어 값이 바뀜)
          결근(available=False)은 일반 DriverAvailability도 저장함
          Agent2Availability는 work_windows가 빈 값이어도 그대로 저장함 (읽으면 같은 값)
        """
        where = f"{AVAILABILITY_FILE} 저장"
        _check_driver_ids(
            self._drivers, company_id, [a.driver_id for a in availability], where
        )
        seen: set[str] = set()
        for a in availability:
            row_where = f"{where} 행 driver_id={a.driver_id}"
            if str(a.driver_id) in seen:
                raise ValueError(f"{row_where}: 같은 기사의 행이 두 번 있습니다")
            seen.add(str(a.driver_id))
            _check_savable(a, work_date, row_where)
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
        _check_driver_ids(
            self._drivers,
            company_id,
            [a.detail.driver_id for a in assignments],
            f"{ASSIGNMENTS_FILE} 저장",
        )
        for a in assignments:
            interval = a.detail.interval
            _check_span(
                interval.start,
                interval.end,
                f"{ASSIGNMENTS_FILE} 저장 행 id={a.assignment_id}",
            )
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

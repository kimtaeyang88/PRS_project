"""공용 기사 예약과 일자별 입력을 같은 규칙으로 검증해 전날 예측에 연결한다."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Handover, Leg, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.rules import KST

from ...domain.headcount.company_car import schedule_company_runs
from ...domain.headcount.headcount import Forecast, forecast_headcount
from ...domain.headcount.models import (
    CompanyTrip,
    DriverWindow,
    RouteJob,
    Timetable,
    TravelRules,
    as_route_jobs,
)
from .validation import (
    identifier,
    parse_company_runs,
    parse_drivers,
    read_rules,
    require,
    texts,
)

ALLOWED = {
    "meta",
    "work_date",
    "rules_override",
    "jobs",
    "driver_availability",
    "company_runs",
    "site_notices",
    "what_if_queries",
}


@dataclass(frozen=True, slots=True)
class Scenario:
    """평소와 혼잡 때 같은 원본 예약을 사용하는 하루 단위 입력."""

    scenario_id: str
    title: str
    day: str
    tags: tuple[str, ...]
    jobs: tuple[RouteJob, ...]
    rules: TravelRules
    drivers: tuple[DriverWindow, ...] | None
    vehicles: tuple[CompanyTrip, ...]
    memos: tuple[str, ...]
    notices: tuple[str, ...]
    questions: tuple[str, ...]
    cancelled: int = 0
    busy_vehicles: tuple[CompanyTrip, ...] = ()
    busy_warnings: tuple[str, ...] = ()


def forecast_day_ahead(
    jobs: Sequence[DriverJob],
    *,
    work_date: date,
    rules: TravelRules,
    timetable: Timetable,
) -> Forecast:
    """명단 없이 예약에 필요한 경로 수만 구한다."""
    return forecast_headcount(as_route_jobs(jobs, work_date), rules, timetable)


def _availability(
    roster: Sequence[DriverAvailability] | None,
    profiles: Mapping[str, dict] | None,
) -> list[dict] | None:
    """팀의 출근 여부와 근무조를 유지하고 개인별 이동 조건만 더한다."""
    details = profiles or {}
    require(
        set(details) <= {driver.driver_id for driver in roster or ()},
        "명단에 없는 기사 프로필",
    )
    if roster is None:
        return None
    people = []
    for driver in roster:
        profile = details.get(driver.driver_id, {})
        require(
            isinstance(profile, dict)
            and not (set(profile) & {"driver_id", "shift", "available"}),
            "공유 도메인 속성 덮어쓰기 금지",
        )
        people.append(
            {
                "driver_id": driver.driver_id,
                "shift": str(driver.shift),
                "available": driver.available,
                "location": driver.start_location,
                **profile,
            }
        )
    return people


def team_scenario(
    jobs: Sequence[DriverJob],
    *,
    work_date: date,
    roster: Sequence[DriverAvailability] | None = None,
    profiles: Mapping[str, dict] | None = None,
    overrides: dict | None = None,
    company_runs: Sequence[dict] = (),
    notes: Mapping[tuple[str, str], str] | None = None,
    notices: Sequence[str] = (),
    queries: Sequence[str] = (),
) -> Scenario:
    """활성 예약과 출근 정보로 하루 입력을 만든다. 명시한 회사차 운행만 선택적으로 검증한다."""
    active = as_route_jobs(jobs, work_date)
    memo = notes or {}
    require(
        set(memo) <= {(job.reservation_id, job.leg) for job in active},
        "예약을 찾지 못한 메모",
    )
    memos: list[str] = []
    for job in active:
        identifier(job.reservation_id)
        note = memo.get((job.reservation_id, job.leg))
        if note is not None:
            memos.extend(f"{job.key} {line}" for line in texts([note]))
    return build_scenario(
        day=work_date,
        jobs=active,
        meta={"id": "driver_input", "title": "기사 전날 검토"},
        availability=_availability(roster, profiles),
        overrides=overrides,
        company_runs=list(company_runs),
        memos=tuple(memos),
        notices=list(notices),
        questions=list(queries),
    )


def build_scenario(
    *,
    day: date,
    jobs: tuple[RouteJob, ...],
    meta: dict,
    availability: list[dict] | None,
    overrides: dict | None,
    company_runs: list[dict],
    memos: tuple[str, ...],
    notices: list[str] | None,
    questions: list[str] | None,
    cancelled: int = 0,
) -> Scenario:
    """공용 객체로 받은 입력과 JSON으로 받은 입력에 같은 출근·운행 규칙을 적용한다."""
    require(isinstance(meta, dict), "meta 누락")
    case_id = identifier(meta.get("id"))
    title = meta.get("title", case_id)
    require(isinstance(title, str) and 0 < len(title) <= 140, "시나리오 제목 확인")
    tags = texts(meta.get("tags", []))
    require(
        len(jobs) <= 160 and len({job.key for job in jobs}) == len(jobs),
        "활성 예약 JobKey 중복 또는 160건 초과",
    )
    rules = read_rules({} if overrides is None else overrides)
    drivers, driver_ids = parse_drivers(availability, rules)
    vehicles, busy_vehicles, warnings = schedule_company_runs(
        parse_company_runs(company_runs), driver_ids, rules
    )
    queries = texts(questions)
    require(
        len(queries) <= 4 and len(memos) <= 40,
        "한 비교에서 가정 질문 4개·예약 메모 40개까지 지원",
    )
    return Scenario(
        scenario_id=case_id,
        title=title,
        day=day.isoformat(),
        tags=tags,
        jobs=jobs,
        rules=rules,
        drivers=drivers,
        vehicles=vehicles,
        memos=memos,
        notices=texts(notices),
        questions=queries,
        cancelled=cancelled,
        busy_vehicles=busy_vehicles,
        busy_warnings=warnings,
    )


def _job(row: dict) -> DriverJob:
    """JSON 입력은 한국 시각을 명시한다. 공용 객체로 들어오는 경우에는 시차를 변환할 수 있다."""
    require(
        isinstance(row, dict)
        and set(row)
        <= {
            "reservation_id",
            "leg",
            "terminal",
            "method",
            "handover",
            "scheduled_at",
            "status",
            "memo",
        },
        "예약 필드 확인",
    )
    reservation_id = identifier(row.get("reservation_id"))
    leg = row.get("leg")
    terminal = row.get("terminal")
    handover = row.get("method", row.get("handover", "FACE_TO_FACE"))
    if (
        not isinstance(leg, str)
        or leg not in ("INTAKE", "RELEASE")
        or not isinstance(terminal, str)
        or terminal not in ("T1", "T2")
    ):
        raise ValueError("입출고와 터미널 확인")
    require(
        handover in ("FACE_TO_FACE", "CONTACTLESS")
        and row.get("handover", handover) == handover,
        "인계 방식 확인",
    )
    scheduled = row.get("scheduled_at")
    if not isinstance(scheduled, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T[0-2]\d:[0-5]\d(?::00)?\+09:00", scheduled
    ):
        raise ValueError("scheduled_at은 분 단위 +09:00 KST ISO-8601 시각이어야 합니다")
    when = datetime.fromisoformat(scheduled)
    require(when.utcoffset() == KST.utcoffset(None), "업무 시간대 불일치")
    return DriverJob(
        reservation_id=reservation_id,
        leg=Leg(leg),
        terminal=Terminal(terminal),
        scheduled_at=when,
        handover=Handover(handover),
    )


def _jobs(
    rows: list[dict], day: date
) -> tuple[tuple[RouteJob, ...], tuple[str, ...], int]:
    """취소한 예약과 해당 메모를 함께 뺀다. 같은 예약의 입고와 출고는 다른 작업이다."""
    require(isinstance(rows, list) and len(rows) <= 160, "예약은 목록으로 최대 160행")
    active = []
    memos = []
    for row in rows:
        job = _job(row)
        require(job.scheduled_at.date() == day, "업무일 또는 시간대 불일치")
        status = row.get("status", "ACTIVE")
        require(
            status in ("ACTIVE", "CANCELLED", "CANCELED", "CONFIRMED"),
            "유효하지 않은 예약 상태",
        )
        if status in ("CANCELLED", "CANCELED"):
            continue
        active.append(job)
        if row.get("memo") is not None:
            for note in texts([row["memo"]]):
                memos.append(f"{job.reservation_id}/{job.leg} {note}")
    return as_route_jobs(active, day), tuple(memos), len(rows) - len(active)


def parse_case(data: dict) -> Scenario:
    """브라우저 또는 테스트에서 전달한 한 업무일의 입력을 검증한다."""
    require(
        isinstance(data, dict) and not set(data) - ALLOWED,
        "지원하지 않는 시나리오 필드",
    )
    require(
        isinstance(data.get("work_date"), str)
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", data["work_date"]),
        "work_date는 YYYY-MM-DD",
    )
    day = date.fromisoformat(data["work_date"])
    rows, meta = data.get("jobs"), data.get("meta")
    if not isinstance(rows, list) or not isinstance(meta, dict):
        raise ValueError("예약 목록과 meta를 확인하세요")
    jobs, memos, cancelled = _jobs(rows, day)
    return build_scenario(
        day=day,
        jobs=jobs,
        meta=meta,
        availability=data.get("driver_availability"),
        overrides=data.get("rules_override"),
        company_runs=data.get("company_runs", []),
        memos=memos,
        notices=data.get("site_notices"),
        questions=data.get("what_if_queries"),
        cancelled=cancelled,
    )

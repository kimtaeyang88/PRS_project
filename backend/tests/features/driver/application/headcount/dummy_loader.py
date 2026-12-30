"""agent 1의 더미 입력을 읽는다. 각 테스트가 만든 예약과 근무표만 사용한다."""

import json
from datetime import date, datetime
from pathlib import Path

from features.driver.application.headcount.comparison import analyse
from features.driver.application.headcount.integration import (
    Scenario,
    forecast_day_ahead,
    parse_case,
    team_scenario,
)
from features.driver.application.headcount.validation import loads
from features.driver.domain.enums import Leg, Shift, Terminal
from features.driver.domain.headcount.models import TravelRules
from features.driver.domain.headcount.timetable import timetable
from features.driver.domain.job import DriverJob
from features.driver.domain.rules import KST

DAY = date(2026, 12, 30)


def appointment(
    reservation_id: str,
    hour: int,
    minute: int = 0,
    leg: Leg = Leg.INTAKE,
    term: Terminal = Terminal.T1,
) -> DriverJob:
    """같은 업무일에 여러 예약을 조합하기 위한 테스트용 공통 예약."""
    return DriverJob(
        reservation_id=reservation_id,
        leg=leg,
        terminal=term,
        scheduled_at=datetime(DAY.year, DAY.month, DAY.day, hour, minute, tzinfo=KST),
    )


def _read(path: Path, required: bool) -> list[dict] | None:
    if not path.exists():
        if required:
            raise FileNotFoundError(f"필수 파일이 없습니다: {path}")
        return None
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"행 목록이 필요합니다: {path.name}")
    return rows


def load_scenario(path: str | Path, *, work_date: date | None = None) -> Scenario:
    """하루 입력 JSON 또는 jobs.json과 선택 근무표가 담긴 폴더를 읽는다."""
    source = Path(path)
    if source.is_file():
        case = parse_case(loads(source.read_text(encoding="utf-8-sig")))
        if work_date is not None and case.day != work_date.isoformat():
            raise ValueError("업무일 불일치")
        return case

    jobs = _read(source / "jobs.json", True)
    if work_date is None:
        raise ValueError("폴더 입력은 업무일을 지정하세요.")
    available = _read(source / "availability.json", False)
    if available is not None:
        available = [{"shift": Shift.ALL_DAY, **row} for row in available]
    return parse_case(
        {
            "meta": {"id": "agent1_test"},
            "work_date": work_date.isoformat(),
            "jobs": jobs,
            "driver_availability": available,
        }
    )


def demand(jobs, **overrides):
    return forecast_day_ahead(
        jobs, work_date=DAY, rules=TravelRules(**overrides), timetable=timetable()
    )


def report(jobs, roster, **kwargs):
    case = team_scenario(jobs, work_date=DAY, roster=roster, **kwargs)
    return analyse(case)

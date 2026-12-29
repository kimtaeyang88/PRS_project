"""더미 시나리오 폴더를 읽어 agent 2 입력 entity로 바꾸는 테스트 도구."""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from features.driver.agent_2.domain.entities import (
    BusyInterval,
    ConfirmedAssignment,
    DriverAvailability,
    DriverJob,
    Handover,
    JobKey,
    Leg,
    Shift,
    Terminal,
)


@dataclass(frozen=True)
class Scenario:
    jobs: tuple[DriverJob, ...]
    availability: tuple[DriverAvailability, ...]
    confirmed: tuple[ConfirmedAssignment, ...]
    excluded_driver_ids: tuple[str, ...]
    expected: dict | None


def _read(path: Path, required: bool):
    if not path.exists():
        if required:
            raise FileNotFoundError(f"필수 파일이 없습니다: {path}")
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"시간대 오프셋이 없는 시각입니다: {value}")
    return parsed


def _job(row: dict) -> DriverJob:
    return DriverJob(
        reservation_id=row["reservation_id"],
        leg=Leg(row["leg"]),
        terminal=Terminal(row["terminal"]),
        scheduled_at=_time(row["scheduled_at"]),
        handover=Handover(row.get("handover", Handover.FACE_TO_FACE)),
    )


def _availability(row: dict) -> DriverAvailability:
    return DriverAvailability(
        driver_id=row["driver_id"],
        available=row["available"],
        shift=Shift(row.get("shift", Shift.ALL_DAY)),
    )


def _confirmed(row: dict) -> ConfirmedAssignment:
    key = JobKey(row["reservation_id"], Leg(row["leg"]))
    interval = BusyInterval(key, _time(row["start"]), _time(row["end"]))
    return ConfirmedAssignment(row["driver_id"], Terminal(row["terminal"]), interval)


def load_scenario(path: str | Path) -> Scenario:
    folder = Path(path)
    jobs = _read(folder / "jobs.json", True)
    availability = _read(folder / "availability.json", True)
    assignments = _read(folder / "assignments.json", False) or []
    excluded = _read(folder / "excluded.json", False) or []
    expected = _read(folder / "expected.json", False)
    return Scenario(
        jobs=tuple(_job(r) for r in jobs),
        availability=tuple(_availability(r) for r in availability),
        confirmed=tuple(_confirmed(r) for r in assignments),
        excluded_driver_ids=tuple(excluded),
        expected=expected,
    )

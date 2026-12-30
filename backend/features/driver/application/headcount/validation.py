"""전날 예약의 시각, 익명 ID, 개인별 이동 기준과 JSON 형식을 확인한다."""

import json
import re
from dataclasses import asdict, replace

from features.driver.domain.driver import GARAGE
from features.driver.domain.enums import Shift

from ...domain.headcount.company_car import CompanyRun
from ...domain.headcount.models import DriverWindow, TravelRules

SHIFTS = {
    Shift.ALL_DAY: "FULL",
    Shift.MORNING: "AM",
    Shift.AFTERNOON: "PM",
    "FULL": "FULL",
    "AM": "AM",
    "PM": "PM",
}

PROFILE_FIELDS = {
    "min_gap_minutes",
    "min_start_gap_minutes",
    "intake_t1",
    "intake_t2",
    "release_t1",
    "release_t2",
}
TIME_KEYS = {"am_start", "am_end", "pm_start", "pm_end", "contactless_intake_deadline"}
RULE_FIELDS = set(asdict(TravelRules())) - {"congested"}


def require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _no_duplicates(items: list[tuple[str, object]]) -> dict:
    out = {}
    for key, value in items:
        require(key not in out, "JSON의 키 중복")
        out[key] = value
    return out


def loads(text: str) -> dict:
    """중복 키로 원본 값이 덮이지 않도록 JSON을 읽는다."""
    require(len(text) <= 250_000, "입력 파일 크기 초과")
    data = json.loads(text, object_pairs_hook=_no_duplicates)
    require(isinstance(data, dict), "JSON 객체가 필요합니다")
    return data


def identifier(value: object) -> str:
    require(
        isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9가-힣_.-]{1,64}", value),
        "유효한 익명 ID가 필요합니다",
    )
    return str(value)


def minute(value: object, *, end: bool = False) -> int:
    require(
        isinstance(value, str) and re.fullmatch(r"(?:[01]\d|2[0-4]):[0-5]\d", value),
        "HH:MM 형식 확인",
    )
    hour, minute_part = map(int, str(value).split(":"))
    require(hour < 24 or (end and minute_part == 0), "시작은 당일 시각이어야 합니다")
    return hour * 60 + minute_part


def minutes_in_range(value: int, minimum: int = 0, maximum: int = 180) -> int:
    require(
        type(value) is int and minimum <= value <= maximum,
        f"{minimum}~{maximum} 사이의 정수 필요",
    )
    return value


def texts(values: object) -> tuple[str, ...]:
    if values is None:
        return ()
    if not isinstance(values, list) or len(values) > 20:
        raise ValueError("메모·질의는 목록으로 20개까지 입력")
    require(
        all(isinstance(x, str) and len(x) <= 400 for x in values),
        "각 문장은 400자 이하",
    )
    return tuple(x.strip() for x in values if x.strip())


def read_rules(
    values: dict, base: TravelRules | None = None, personal: bool = False
) -> TravelRules:
    """예약 전체에 쓸 기본값 또는 기사 본인에게만 적용할 조건을 만든다."""
    require(
        isinstance(values, dict)
        and not (set(values) - (PROFILE_FIELDS if personal else RULE_FIELDS)),
        "지원하지 않는 배정 규칙",
    )
    # 입력의 개인 예외로 팀 공통 근무조 경계는 바꿀 수 없다.
    parsed: dict = {}
    for key, val in values.items():
        if key in TIME_KEYS:
            parsed[key] = minute(val, end=key.endswith(("end", "deadline")))
        elif key in {"yard_enabled", "return_home", "lot_full", "allow_special"}:
            require(type(val) is bool, "참·거짓 값 필요")
            parsed[key] = val
        else:
            parsed[key] = minutes_in_range(
                val,
                1 if key.startswith(("release_t", "intake_t", "yard_shuttle")) else 0,
            )
    return replace(base or TravelRules(), **parsed)


def parse_drivers(
    available: list[dict] | None, rules: TravelRules
) -> tuple[tuple[DriverWindow, ...] | None, set[str]]:
    """출근 가능한 기사만 경로에 넣고 전체 기사 ID는 회사차 차주와 중복 여부를 확인할 때 쓴다."""
    if available is None:
        return None, set()
    drivers = []
    driver_ids = set()
    require(isinstance(available, list) and len(available) <= 60, "근무표는 최대 60행")
    for row in available:
        require(
            isinstance(row, dict)
            and set(row)
            <= {
                "driver_id",
                "shift",
                "available",
                "start",
                "end",
                "location",
                *PROFILE_FIELDS,
            },
            "근무표 필드 확인",
        )
        name = identifier(row.get("driver_id"))
        key = row.get("shift")
        if name in driver_ids or not isinstance(key, str) or key not in SHIFTS:
            raise ValueError("기사 중복 또는 근무조 확인")
        driver_ids.add(name)
        group = SHIFTS[key]
        default = rules.shift_hours(group)
        start = minute(row["start"]) if "start" in row else default[0]
        end = minute(row["end"], end=True) if "end" in row else default[1]
        origin = row.get("location", GARAGE)
        person = read_rules(
            {k: v for k, v in row.items() if k in PROFILE_FIELDS}, rules, True
        )
        require(type(row.get("available")) is bool, "출근 여부는 true/false")
        # 결근한 기사의 근무 시간도 확인한 뒤 경로에서만 뺀다.
        window = DriverWindow(name, group, start, end, origin, person)
        if row["available"]:
            drivers.append(window)
    return tuple(drivers), driver_ids


def parse_company_runs(runs: list[dict]) -> tuple[CompanyRun, ...]:
    """운행표의 형식만 확인한다. 운행 시간과 차주 규칙은 domain에서 확인한다."""
    require(isinstance(runs, list) and len(runs) <= 30, "회사차 표는 최대 30행")
    out = []
    for row in runs:
        require(
            isinstance(row, dict)
            and set(row)
            <= {"vehicle", "owner", "depart", "terminal", "drive", "dwell"},
            "운행표 필드 확인",
        )
        car = row.get("vehicle")
        terminal = row.get("terminal")
        if not isinstance(car, str) or not isinstance(terminal, str):
            raise ValueError("차량·목적지 확인")
        out.append(
            CompanyRun(
                car,
                identifier(row.get("owner")),
                terminal,
                minute(row.get("depart")),
                minutes_in_range(row["drive"], 0, 60) if "drive" in row else None,
                minutes_in_range(row.get("dwell", 3), 0, 60),
            )
        )
    return tuple(out)

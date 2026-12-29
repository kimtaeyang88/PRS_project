"""전날 예약의 시각, 익명 ID, 개인별 이동 기준과 JSON 형식을 확인한다."""

import json
import re
from dataclasses import asdict, replace

from ..domain.entities import Shift
from ..domain.models import CompanyTrip, DriverWindow, TravelRules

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
        default = {
            "FULL": (rules.am_start, rules.pm_end),
            "AM": (rules.am_start, rules.am_end),
            "PM": (rules.pm_start, rules.pm_end),
        }[group]
        start = minute(row["start"]) if "start" in row else default[0]
        end = minute(row["end"], end=True) if "end" in row else default[1]
        origin = row.get("location", "G")
        require(
            start < end and origin in ("G", "T1", "T2"), "근무 시작·종료와 출근지 확인"
        )
        require(
            group == "FULL" or default[0] <= start < end <= default[1],
            "오전·오후 근무 범위 초과",
        )
        person = read_rules(
            {k: v for k, v in row.items() if k in PROFILE_FIELDS}, rules, True
        )
        require(type(row.get("available")) is bool, "출근 여부는 true/false")
        if row["available"]:
            drivers.append(DriverWindow(name, group, start, end, origin, person))
    return tuple(drivers), driver_ids


def _round_trip(
    car: str, owner: str, terminal: str, depart: int, drive: int, dwell: int
) -> tuple[CompanyTrip, CompanyTrip]:
    """한 차가 차고지에서 출발해 터미널 정차 후 돌아오는 두 편을 만든다."""
    arrival = depart + drive
    back = arrival + dwell
    return (
        CompanyTrip(car, owner, "G", terminal, depart, arrival),
        CompanyTrip(car, owner, terminal, "G", back, back + drive),
    )


def company_trips(
    runs: list[dict], driver_ids: set[str], rules: TravelRules
) -> tuple[tuple[CompanyTrip, ...], tuple[CompanyTrip, ...], tuple[str, ...]]:
    """평소와 혼잡을 나눠 차량별 왕복 중복과 07시 복귀를 확인한다."""
    seats: list[CompanyTrip] = []
    rush_seats: list[CompanyTrip] = []
    warnings = []
    busy_end_by_car: dict[str, int] = {}
    owners: dict[str, str] = {}
    last_end: dict[str, int] = {}
    require(isinstance(runs, list) and len(runs) <= 30, "회사차 표는 최대 30행")
    require(all(isinstance(row, dict) for row in runs), "운행표 필드 확인")
    busy_rules = rules.busy()
    for row in sorted(runs, key=lambda item: str(item.get("depart"))):
        require(
            set(row) <= {"vehicle", "owner", "depart", "terminal", "drive", "dwell"},
            "운행표 필드 확인",
        )
        car = row.get("vehicle")
        owner = identifier(row.get("owner"))
        terminal = row.get("terminal")
        if (
            not isinstance(car, str)
            or not isinstance(terminal, str)
            or car not in ("승용차", "쏘렌토")
            or terminal not in ("T1", "T2")
        ):
            raise ValueError("차량·목적지 확인")
        require(
            owner not in driver_ids
            and owners.get(car, owner) == owner
            and not any(k != car and v == owner for k, v in owners.items()),
            "기사 외 차량별 전용 차주 필요",
        )
        depart = minute(row.get("depart"))
        drive = minutes_in_range(
            row.get("drive", rules.company_minutes(terminal)),
            rules.company_minutes(terminal),
            60,
        )
        dwell = minutes_in_range(row.get("dwell", 3), 0, 60)
        normal = _round_trip(car, owner, terminal, depart, drive, dwell)
        require(
            depart >= 5 * 60
            and normal[1].arrive <= 7 * 60
            and depart >= last_end.get(car, 0),
            "회사차 05~07 왕복 또는 운행 중복 확인",
        )
        owners[car] = owner
        last_end[car] = normal[1].arrive
        seats.extend(normal)

        busy_drive = max(drive, busy_rules.company_minutes(terminal))
        busy = _round_trip(car, owner, terminal, depart, busy_drive, dwell)
        if busy[1].arrive > 7 * 60 or depart < busy_end_by_car.get(car, 0):
            warnings.append(
                f"{car} {row['depart']} 출발은 혼잡 시 07시 복귀 또는 이전 운행과 겹쳐 제외했습니다."
            )
            continue
        busy_end_by_car[car] = busy[1].arrive
        rush_seats.extend(busy)
    return tuple(seats), tuple(rush_seats), tuple(warnings)

"""회사차 운행 규칙. 기사가 아닌 차주가 운전하는 두 대의 왕복 운행을 확인한다."""

from collections.abc import Collection, Sequence
from typing import NamedTuple

from .models import CompanyTrip, TravelRules
from .movement import clock

COMPANY_CARS = ("승용차", "쏘렌토")
FIRST_DEPARTURE = 5 * 60
# 가정 : 07시를 차고지 복귀 마감으로 본다. 출발 마감인지는 현장 확인이 필요하다.
RETURN_DEADLINE = 7 * 60
MAX_DRIVE_MINUTES = 60


class CompanyRun(NamedTuple):
    """차고지에서 출발하는 왕복 한 번의 계획. drive를 생략하면 평소 이동 시간을 쓴다."""

    vehicle: str
    owner: str
    terminal: str
    depart: int
    drive: int | None = None
    dwell: int = 3


def _round_trip(run: CompanyRun, drive: int) -> tuple[CompanyTrip, CompanyTrip]:
    """한 차가 차고지에서 출발해 터미널 정차 후 돌아오는 두 편을 만든다."""
    car, owner, terminal, depart = run[:4]
    arrival = depart + drive
    back = arrival + run.dwell
    return (
        CompanyTrip(car, owner, "G", terminal, depart, arrival),
        CompanyTrip(car, owner, terminal, "G", back, back + drive),
    )


def schedule_company_runs(
    runs: Sequence[CompanyRun], driver_ids: Collection[str], rules: TravelRules
) -> tuple[tuple[CompanyTrip, ...], tuple[CompanyTrip, ...], tuple[str, ...]]:
    """평소와 혼잡을 나눠 차량별 왕복 중복과 07시 복귀를 확인한다."""
    seats: list[CompanyTrip] = []
    rush_seats: list[CompanyTrip] = []
    warnings = []
    busy_end_by_car: dict[str, int] = {}
    owners: dict[str, str] = {}
    last_end: dict[str, int] = {}
    busy_rules = rules.busy()
    for run in sorted(runs, key=lambda item: item.depart):
        car, owner, terminal, depart = run[:4]
        if car not in COMPANY_CARS or terminal not in ("T1", "T2"):
            raise ValueError("차량·목적지 확인")
        if (
            owner in driver_ids
            or owners.get(car, owner) != owner
            or any(k != car and v == owner for k, v in owners.items())
        ):
            raise ValueError("기사 외 차량별 전용 차주 필요")
        shortest = rules.company_minutes(terminal)
        drive = shortest if run.drive is None else run.drive
        if not shortest <= drive <= MAX_DRIVE_MINUTES:
            raise ValueError(f"{shortest}~{MAX_DRIVE_MINUTES} 사이의 정수 필요")
        normal = _round_trip(run, drive)
        if (
            depart < FIRST_DEPARTURE
            or normal[1].arrive > RETURN_DEADLINE
            or depart < last_end.get(car, 0)
        ):
            raise ValueError("회사차 05~07 왕복 또는 운행 중복 확인")
        owners[car] = owner
        last_end[car] = normal[1].arrive
        seats.extend(normal)

        busy = _round_trip(run, max(drive, busy_rules.company_minutes(terminal)))
        if busy[1].arrive > RETURN_DEADLINE or depart < busy_end_by_car.get(car, 0):
            warnings.append(
                f"{car} {clock(depart)} 출발은 혼잡 시 07시 복귀 또는 이전 운행과 겹쳐 제외했습니다."
            )
            continue
        busy_end_by_car[car] = busy[1].arrive
        rush_seats.extend(busy)
    return tuple(seats), tuple(rush_seats), tuple(warnings)

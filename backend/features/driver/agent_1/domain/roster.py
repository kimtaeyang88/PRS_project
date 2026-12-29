"""전날 근무표에서 실제로 약속을 지킬 수 있는지 점검한다. 기사 선별과 최종 배정은 각 담당이 결정한다."""

from collections import Counter
from dataclasses import dataclass

from .models import (
    COMPANY_SEATS,
    CompanyTrip,
    DriverWindow,
    Route,
    RouteJob,
    Timetable,
    TravelRules,
)
from .movement import clock, describe, fixed_order, make_route


@dataclass(frozen=True, slots=True)
class State:
    """한 근무표 후보의 기사별 경로, 회사차 사용 좌석과 미배정 사유."""

    plans: tuple[Route, ...]
    seats: tuple[int, ...]
    missed: tuple[tuple[str, str], ...] = ()
    pending: int = 0
    cost: int = 0

    def rank(self) -> tuple[int, int, int]:
        return len(self.missed), self.pending, self.cost


def _choices(
    state: State,
    job: RouteJob,
    drivers: tuple[DriverWindow, ...],
    rules: TravelRules,
    timetable: Timetable,
    vehicles: tuple[CompanyTrip, ...],
    buffer: int,
) -> list[State]:
    """한 예약을 추가할 때 동등한 근무 조건과 업무 이력을 가진 기사는 한 번만 시도한다."""
    choices = []
    tried = set()
    reasons: dict[str, str] = {}
    for i, worker in enumerate(drivers):
        previous = state.plans[i]
        tasks = tuple(step.job for step in previous.steps)
        equivalent = (
            worker.start,
            worker.end,
            worker.location,
            worker.rules,
            worker.shift,
            tasks,
        )
        if equivalent in tried:
            continue
        tried.add(equivalent)
        occupied = list(state.seats)
        for key in previous.seats:
            occupied[key] -= 1
        # 고정 업무는 시간순으로 추가하고 비대면 입고는 빈자리도 확인한다.
        positions = range(len(tasks), -1, -1) if job.flex else (len(tasks),)
        for position in positions:
            plan = make_route(
                (*tasks[:position], job, *tasks[position:]),
                worker.rules,
                timetable,
                buffer,
                location=worker.location,
                begin=worker.start,
                until=worker.end,
                home=rules.return_home,
                seats=vehicles,
                occupied=tuple(occupied),
                defer=True,
            )
            if plan.error or plan.pending_home:
                reasons.setdefault(plan.error or plan.pending_home, worker.driver_id)
            if plan.error:
                continue
            booked = occupied.copy()
            for key in plan.seats:
                booked[key] += 1
            pending = (
                state.pending
                + int(bool(plan.pending_home))
                - int(bool(previous.pending_home))
            )
            # 동률이면 신규 기사 투입과 회사차 이용이 적은 쪽을 우선한다.
            cost = (
                state.cost
                + (0 if tasks else 100)
                + 4 * (len(plan.seats) - len(previous.seats))
                + len(tasks)
            )
            choices.append(
                State(
                    (*state.plans[:i], plan, *state.plans[i + 1 :]),
                    tuple(booked),
                    state.missed,
                    pending,
                    cost,
                )
            )
    details = sorted(reasons, key=lambda line: "좌석 소진" not in line)[:3]
    message = " / ".join(f"{reasons[reason]} · {reason}" for reason in details) or (
        "다른 예약과의 조합을 우선함" if drivers else "출근 가능 기사 없음"
    )
    choices.append(
        State(
            state.plans,
            state.seats,
            (*state.missed, (job.key, message)),
            state.pending,
            state.cost,
        )
    )
    return choices


def check_roster(
    jobs: tuple[RouteJob, ...],
    rules: TravelRules,
    timetable: Timetable,
    drivers: tuple[DriverWindow, ...] | None,
    vehicles: tuple[CompanyTrip, ...],
    buffer: int = 0,
) -> dict:
    """근무표 미입력과 출근자 0명을 구분한다. 경로 탐색을 줄인 경우 결과에 표시한다."""
    if drivers is None:
        return {
            "known": False,
            "complete": False,
            "unassigned": [],
            "team": None,
            "available": None,
            "paths": [],
            "vehicle_seats": [],
        }
    fixed = sorted(
        (job for job in jobs if not job.flex), key=lambda job: fixed_order(job, rules)
    )
    flex = sorted(
        (job for job in jobs if job.flex), key=lambda job: (-job.minute, job.key)
    )
    size = len(drivers) * len(jobs)
    width = 3 if size > 3500 else (6 if size > 1000 else 24)
    empty = State(tuple(Route() for _ in drivers), (0,) * len(vehicles))
    frontier = [empty]
    trimmed = False
    for job in fixed + flex:
        choices = [
            candidate
            for state in frontier
            for candidate in _choices(
                state, job, drivers, rules, timetable, vehicles, buffer
            )
        ]
        choices.sort(key=State.rank)
        if len(choices) > width:
            trimmed = True
        frontier = choices[:width]
        # 퇴근 전 복귀가 가능한 후보를 최소 한 개 남긴다.
        if not any(candidate.pending == 0 for candidate in frontier):
            frontier[-1] = next(
                candidate for candidate in choices if candidate.pending == 0
            )
    best = next(candidate for candidate in frontier if candidate.pending == 0)
    return _report(best, jobs, drivers, vehicles, rules, width, trimmed)


def _report(
    best: State,
    jobs: tuple[RouteJob, ...],
    drivers: tuple[DriverWindow, ...],
    vehicles: tuple[CompanyTrip, ...],
    rules: TravelRules,
    width: int,
    trimmed: bool,
) -> dict:
    """확정한 후보의 근무 범위, 예약 누락·중복과 편도별 정원을 한 번 더 검산한다."""
    paths = []
    staff: Counter[str] = Counter()
    assigned: list[str] = []
    reserved = [0] * len(vehicles)
    for route, driver in zip(best.plans, drivers, strict=True):
        if not route.steps:
            continue
        if (
            route.error
            or route.pending_home
            or (
                rules.return_home
                and route.steps[-1].job.destination != "G"
                and route.home is None
            )
        ):
            raise ValueError("퇴근 조건 불충족")
        end = route.home.arrive if route.home else route.steps[-1].end
        if route.steps[0].transfer.ready < driver.start or end > driver.end:
            raise ValueError("근무시간 위반")
        for key in route.seats:
            reserved[key] += 1
        staff[driver.shift] += 1
        assigned.extend(step.job.key for step in route.steps)
        paths.append(
            {
                "driver": driver.driver_id,
                "shift": driver.shift,
                "start": clock(driver.start),
                "origin": driver.location,
                "end": clock(driver.end),
                "steps": describe(route),
                "home": route.home.mode if route.home else "",
                "completed": clock(end),
                "seats": list(route.seats),
            }
        )
    if sorted(assigned + [key for key, _ in best.missed]) != sorted(
        job.key for job in jobs
    ):
        raise ValueError("예약 중복·누락")
    if tuple(reserved) != best.seats or any(
        key > COMPANY_SEATS or key < 0 for key in reserved
    ):
        raise ValueError("차량별 좌석 불일치")
    return {
        "known": True,
        "available": len(drivers),
        "available_by_shift": dict(Counter(driver.shift for driver in drivers)),
        "complete": not best.missed,
        "active": sum(staff.values()),
        "team": dict(staff),
        "paths": paths,
        "width": width,
        "pruned": trimmed,
        "unassigned": [{"job": key, "reason": reason} for key, reason in best.missed],
        "vehicle_seats": [
            {
                "vehicle": leg.vehicle,
                "route": leg.origin + "→" + leg.destination,
                "depart": clock(leg.depart),
                "arrive": clock(leg.arrive),
                "riders": reserved[i],
                "capacity": COMPANY_SEATS,
            }
            for i, leg in enumerate(vehicles)
        ],
    }

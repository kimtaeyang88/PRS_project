"""기사 한 명이 예약을 차례로 소화할 수 있는지 확인한다. 고객 차량에는 기사 한 명만 탄다."""

from bisect import bisect_left

from features.driver.domain.enums import Handover

from .models import (
    COMPANY_SEATS,
    CompanyTrip,
    Move,
    Route,
    RouteJob,
    Step,
    Timetable,
    TravelRules,
)


def clock(minute: int) -> str:
    if minute < 0:
        return "전일 " + clock(minute + 1440)
    return f"{minute // 60:02d}:{minute % 60:02d}"


def target(job: RouteJob, rules: TravelRules) -> int:
    advance = (
        rules.contactless_release_lead_minutes
        if job.out and job.handover == Handover.CONTACTLESS
        else 0
    )
    return job.minute - advance


def interval(
    job: RouteJob, rules: TravelRules, start_at: int | None = None
) -> tuple[int, int, int]:
    """출고는 약속에서 준비와 운전을 역산한다. 입고는 촬영과 설명을 포함한 총시간이다."""
    minute = target(job, rules) if start_at is None else start_at
    if job.out:
        driving = rules.release_t1 if job.terminal == "T1" else rules.release_t2
        return minute - rules.preparation - driving - rules.lot_delay, minute, minute
    total = rules.intake_t1 if job.terminal == "T1" else rules.intake_t2
    return minute, minute + total, minute + total


def _seat_counts(
    seats: tuple[CompanyTrip, ...], counts: tuple[int, ...]
) -> tuple[int, ...]:
    """점유량을 생략하면 전 좌석이 비어 있다. 운행별로 잘못 준 값은 거부한다."""
    if not counts:
        return (0,) * len(seats)
    if len(counts) != len(seats) or any(
        type(n) is not int or not 0 <= n <= COMPANY_SEATS for n in counts
    ):
        raise ValueError("운행별 좌석 점유량은 0~4의 정수로 입력하세요")
    return counts


def reposition(
    origin: str,
    destination: str,
    ready: int,
    due: int,
    rules: TravelRules,
    timetable: Timetable,
    seats: tuple[CompanyTrip, ...] = (),
    used: tuple[int, ...] = (),
) -> Move | str:
    """출근지 또는 앞 업무 종료지에서 다음 업무의 시작지까지 갈 수 있는 수단을 찾는다."""
    used = _seat_counts(seats, used)
    if ready > due:
        return f"이동 전부터 {ready - due}분 부족"
    if origin == destination:
        return Move(origin, destination, ready, ready, ready, "STAY")
    if "G" in (origin, destination):
        # 셔틀로 제시간에 도착하면 회사차 좌석을 남겨 둔다.
        duration = rules.yard_minutes(destination if origin == "G" else origin)
        if rules.yard_enabled and ready + duration <= due:
            return Move(origin, destination, ready, ready, ready + duration, "YARD")
        eligible = [
            i
            for i, trip in enumerate(seats)
            if trip.origin == origin
            and trip.destination == destination
            and ready <= trip.depart
            and trip.arrive <= due
        ]
        possible = [i for i in eligible if used[i] < COMPANY_SEATS]
        if possible:
            trip_index = min(possible, key=lambda i: (seats[i].arrive, i))
            leg = seats[trip_index]
            return Move(
                origin,
                destination,
                ready,
                leg.depart,
                leg.arrive,
                leg.vehicle,
                trip_index,
            )
        bus = (
            f"셔틀 {clock(ready + duration)} 도착, {ready + duration - due}분 부족"
            if rules.yard_enabled
            else "차고지 셔틀 제외"
        )
        return ("회사차 좌석 소진 · " if eligible else "") + bus
    from_t1 = origin == "T1"
    departures = timetable.t1_t2 if from_t1 else timetable.t2_t1
    if not from_t1 and rules.allow_special:
        departures = tuple(sorted((*departures, *timetable.marked_t2_t1)))
    i = bisect_left(departures, ready + rules.before_board)
    if i == len(departures):
        return "탑승할 셔틀 없음"
    departure = departures[i]
    minutes = timetable.offsets[0 if from_t1 else 1]
    # 정류장 도착과 고객을 만날 수 있는 시각을 구분한다.
    arrival = departure + minutes + rules.after_board
    if arrival > due:
        return f"{clock(departure)} 출발 → {clock(arrival)} 약속 장소 도착, {arrival - due}분 부족"
    return Move(
        origin,
        destination,
        ready,
        departure,
        arrival,
        "04"
        if from_t1
        else ("03-S" if departure in timetable.marked_t2_t1 else "03-E"),
    )


def make_route(
    jobs: tuple[RouteJob, ...],
    rules: TravelRules,
    timetable: Timetable,
    buffer: int = 0,
    *,
    location: str | None = None,
    begin: int = 0,
    until: int = 2880,
    home: bool = False,
    seats: tuple[CompanyTrip, ...] = (),
    occupied: tuple[int, ...] = (),
    defer: bool = False,
) -> Route:
    """한 번 넣은 예약도 순서가 바뀌면 첫 이동부터 퇴근까지 다시 확인한다."""
    steps: list[Step] = []
    bookings: list[int] = []
    used = list(_seat_counts(seats, occupied))
    location_now = location or (jobs[0].origin if jobs else "G")
    ready = begin
    for job in jobs:
        start, reach, end = interval(job, rules)
        if start < 0:
            return Route(error="전날 출발 필요")
        due = start
        if job.flex:
            due = min(rules.contactless_intake_deadline, until) - (reach - start)
            if start > due:
                return Route(error="비대면 회수 마감 초과")
        earliest = steps[-1].start + rules.min_start_gap_minutes if steps else begin
        if earliest > due:
            return Route(error="시작 간격 또는 출근 시각 부족")
        move = reposition(
            location_now, job.origin, ready, due, rules, timetable, seats, tuple(used)
        )
        if isinstance(move, str):
            return Route(error=move)
        if job.flex:
            start, reach, end = interval(job, rules, max(move.arrive, earliest, start))
        if end > until:
            return Route(error=f"근무 종료 후 {clock(end)} 완료")
        if move.seat is not None:
            bookings.append(move.seat)
            used[move.seat] += 1
        steps.append(Step(job, start, reach, end, move))
        location_now = job.destination
        ready = end + rules.min_gap_minutes + buffer
    final: Move | None = None
    if steps and home and location_now != "G":
        back = reposition(
            location_now,
            "G",
            steps[-1].end,
            until,
            rules,
            timetable,
            seats,
            tuple(used),
        )
        if isinstance(back, str):
            reason = "퇴근 전 복귀 불가 · " + back
            if defer:
                return Route(tuple(steps), None, tuple(bookings), pending_home=reason)
            return Route(error=reason)
        final = back
        if final.seat is not None:
            bookings.append(final.seat)
    return Route(tuple(steps), final, tuple(bookings))


def fixed_order(job: RouteJob, rules: TravelRules) -> tuple[int, bool, str]:
    return target(job, rules), not job.out, job.key


def describe(path: Route) -> list[dict]:
    return [
        {
            "job": step.job.key,
            "terminal": step.job.terminal,
            "from": step.job.origin,
            "to": step.job.destination,
            "start": clock(step.start),
            "reached": clock(step.reach),
            "finish": clock(step.end),
            "transfer": step.transfer.mode,
            "transfer_from": step.transfer.origin,
            "ready": clock(step.transfer.ready),
            "departure": clock(step.transfer.depart),
            "arrival": clock(step.transfer.arrive),
            "seat": step.transfer.seat,
        }
        for step in path.steps
    ]

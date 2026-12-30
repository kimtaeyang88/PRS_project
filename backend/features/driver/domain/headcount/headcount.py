"""고정 약속을 한 기사가 처리할 수 있는 경로로 묶고 비대면 입고를 빈 시간에 넣는다."""

from collections import Counter
from dataclasses import asdict, replace
from itertools import pairwise
from typing import TypedDict

from .models import Cover, Move, Route, RouteJob, Step, Timetable, TravelRules
from .movement import clock, describe, fixed_order, interval, make_route, reposition


def _connections(
    fixed: list[RouteJob], rules: TravelRules, timetable: Timetable, buffer: int
) -> list[list[int]]:
    """업무 종료 후 개인 간격과 다음 출발지까지 이동을 감안해 이어 갈 수 있는 예약을 구한다."""
    count = len(fixed)
    spans = [interval(job, rules) for job in fixed]
    edges: list[list[int]] = [[] for _ in fixed]
    for i, job in enumerate(fixed):
        start, _, end = spans[i]
        ready = end + rules.min_gap_minutes + buffer
        for k in range(i + 1, count):
            after = fixed[k]
            due = spans[k][0]
            if due < max(ready, start + rules.min_start_gap_minutes):
                continue
            if isinstance(
                reposition(job.destination, after.origin, ready, due, rules, timetable),
                Move,
            ):
                edges[i].append(k)
    return edges


def _match(edges: list[list[int]]) -> tuple[list[int], list[int]]:
    """최대 이분 매칭으로 한 업무에 앞 업무와 뒤 업무를 하나씩만 연결한다."""
    count = len(edges)
    successor = [-1] * count
    predecessor = [-1] * count

    def match(i: int, seen: set[int]) -> bool:
        for k in edges[i]:
            if k in seen:
                continue
            seen.add(k)
            if predecessor[k] == -1 or match(predecessor[k], seen):
                successor[i], predecessor[k] = k, i
                return True
        return False

    for i in range(count):
        match(i, set())
    return successor, predecessor


def _fixed_paths(
    fixed: list[RouteJob], rules: TravelRules, timetable: Timetable, buffer: int
) -> list[Route]:
    """앞 업무가 없는 예약부터 따라가며 경로마다 한 명으로 가능한지 다시 확인한다."""
    successor, predecessor = _match(_connections(fixed, rules, timetable, buffer))
    paths: list[Route] = []
    for i in range(len(fixed)):
        if predecessor[i] != -1:
            continue
        chain = []
        while i != -1:
            chain.append(fixed[i])
            i = successor[i]
        route = make_route(tuple(chain), rules, timetable, buffer)
        if route.error:
            raise ValueError("고정 경로 재검증 실패")
        paths.append(route)
    return paths


def _insert_pickups(
    order: list[RouteJob],
    paths: list[Route],
    missed: list[tuple[str, str]],
    rules: TravelRules,
    timetable: Timetable,
    buffer: int,
) -> Cover:
    """비대면 입고를 기존 경로에 넣고, 마감을 지키기 어려우면 별도 경로를 만든다."""
    trial = paths.copy()
    unavailable = missed.copy()
    for job in order:
        options = []
        for index, path in enumerate(trial):
            old = tuple(step.job for step in path.steps)
            for position in range(len(old) + 1):
                plan = make_route(
                    (*old[:position], job, *old[position:]), rules, timetable, buffer
                )
                if plan.error:
                    continue
                # 이전 비대면 입고를 과도하게 늦추지 않도록 전체 대기가 적은 순서로 고른다.
                delay = sum(
                    step.start - step.job.minute for step in plan.steps if step.job.flex
                ) - sum(
                    step.start - step.job.minute for step in path.steps if step.job.flex
                )
                options.append(
                    (delay, plan.steps[position].start, len(old), index, position, plan)
                )
        if options:
            _, _, _, index, _, plan = min(options, key=lambda a: a[:5])
            trial[index] = plan
        else:
            plan = make_route((job,), rules, timetable, buffer)
            if plan.error:
                unavailable.append((job.key, plan.error))
            else:
                trial.append(plan)
    return Cover(tuple(trial), tuple(sorted(unavailable)), len(paths), buffer)


def cover(
    jobs: tuple[RouteJob, ...], rules: TravelRules, timetable: Timetable, buffer: int
) -> Cover:
    """고정 업무를 먼저 잇고 비대면 입고는 정순과 역순 결과 중 미처리 건이 적은 쪽을 고른다."""
    fixed = sorted(
        (job for job in jobs if not job.flex), key=lambda job: fixed_order(job, rules)
    )
    missed = [
        (job.key, "전날 출발 필요") for job in fixed if interval(job, rules)[0] < 0
    ]
    active = [job for job in fixed if interval(job, rules)[0] >= 0]
    paths = _fixed_paths(active, rules, timetable, buffer)

    flexible = sorted(
        (job for job in jobs if job.flex), key=lambda job: (job.minute, job.key)
    )
    first = _insert_pickups(flexible, paths, missed, rules, timetable, buffer)
    if len(flexible) < 2 or len(first.paths) == len(paths):
        return first
    second = _insert_pickups(
        list(reversed(flexible)), paths, missed, rules, timetable, buffer
    )
    return min(
        (first, second), key=lambda result: (len(result.missed), len(result.paths))
    )


def shift(step: Step, rules: TravelRules) -> str:
    if rules.am_start <= step.start and step.end <= rules.am_end:
        return "AM"
    if rules.pm_start <= step.start and step.end <= rules.pm_end:
        return "PM"
    return "BRIDGE"


def evidence(plan: Cover, rules: TravelRules) -> dict:
    """동시 작업의 최댓값과 경로 수를 따로 기록한다. 한 경로가 여러 근무조에 걸칠 수 있다."""
    steps = [step for path in plan.paths for step in path.steps]
    keys = [step.job.key for step in steps]
    if len(keys) != len(set(keys)):
        raise ValueError("계산 경로에 동일 업무가 중복됨")
    by_shift = {}
    for group in ("AM", "PM", "BRIDGE"):
        in_group = [step for step in steps if shift(step, rules) == group]
        used = sum(
            any(shift(step, rules) == group for step in path.steps)
            for path in plan.paths
        )
        by_shift[group] = {
            "paths": used,
            "jobs": len(in_group),
            "keys": [step.job.key for step in in_group],
        }
    marks = sorted({minute for step in steps for minute in (step.start, step.end)})
    windows: list[dict] = []
    peak = 0
    timeline = [0] * 96
    for a, b in pairwise(marks):
        active = [step for step in steps if step.start <= a < step.end]
        if not active:
            continue
        for period in range(max(0, a // 15), min(96, (b + 14) // 15)):
            timeline[period] = max(timeline[period], len(active))
        if len(active) > peak:
            peak = len(active)
            windows = []
        if len(active) == peak:
            windows.append(
                {
                    "start": clock(a),
                    "end": clock(b),
                    "count": peak,
                    "jobs": [step.job.key for step in active],
                    "terminals": dict(Counter(step.job.terminal for step in active)),
                }
            )
    return {
        "count": len(plan.paths),
        "fixed_lower_bound": plan.fixed_lower_bound,
        "buffer": plan.buffer,
        "unresolved": [{"job": k, "reason": why} for k, why in plan.missed],
        "by_shift": by_shift,
        "peak_windows": windows,
        "peak": peak,
        "demand_timeline": timeline,
        "paths": [describe(path) for path in plan.paths],
    }


class Forecast(TypedDict):
    """전 건을 소화하지 못한 조건은 None이다. 일부 경로와 사유는 basic·buffered에 보존한다."""

    need_min: int | None
    need_max: int | None
    complete: bool
    normal_complete: bool
    busy_complete: bool
    busy_rules: dict
    exact_fixed_only: bool
    reused_buffered_witness: bool
    by_shift: dict
    peak_windows: list[dict]
    demand_timeline: list[int]
    workload_summary: dict
    basic: dict
    buffered: dict
    rules: dict
    timetable: str


def forecast_headcount(
    jobs: tuple[RouteJob, ...], rules: TravelRules, timetable: Timetable
) -> Forecast:
    """평소와 혼잡 때의 필요 인원을 각각 구한다. 시작·종료 위치 제한이 없는 고정 업무만 최솟값이 보장된다."""
    if len(jobs) > 160 or len({job.key for job in jobs}) != len(jobs):
        raise ValueError("중복된 JobKey 또는 160건 초과")
    if any(
        job.leg not in {"INTAKE", "RELEASE"}
        or job.terminal not in {"T1", "T2"}
        or job.handover not in {"FACE_TO_FACE", "CONTACTLESS"}
        or not 0 <= job.minute < 1440
        for job in jobs
    ):
        raise ValueError("예약 조건 오류")
    base = cover(jobs, rules, timetable, 0)
    rush = rules.busy()
    safe = cover(jobs, rush, timetable, 0)
    reused = False
    if base.missed == safe.missed and len(base.paths) > len(safe.paths):
        # 혼잡 경로가 더 적으면 평소 기준으로도 그 경로를 실제로 따라갈 수 있는지 확인한다.
        proof = tuple(
            make_route(tuple(step.job for step in path.steps), rules, timetable)
            for path in safe.paths
        )
        if not any(v.error for v in proof):
            base = replace(base, paths=proof)
            reused = True
    info, delayed = evidence(base, rules), evidence(safe, rush)
    for item in (info, delayed):
        proof_keys = [step["job"] for route in item["paths"] for step in route] + [
            step["job"] for step in item["unresolved"]
        ]
        if sorted(proof_keys) != sorted(job.key for job in jobs):
            raise ValueError("결과에서 업무 누락")
    flex = sum(job.flex for job in jobs)
    return {
        "need_min": None if base.missed else info["count"],
        "need_max": None if safe.missed else delayed["count"],
        "complete": not (base.missed or safe.missed),
        "normal_complete": not base.missed,
        "busy_complete": not safe.missed,
        "busy_rules": asdict(rush),
        "exact_fixed_only": not flex and not (base.missed or safe.missed),
        "reused_buffered_witness": reused,
        "by_shift": {
            k: {
                "basic": v["paths"],
                "buffered": delayed["by_shift"][k]["paths"],
                "jobs": v["jobs"],
                "keys": v["keys"],
                "buffered_keys": delayed["by_shift"][k]["keys"],
            }
            for k, v in info["by_shift"].items()
        },
        "peak_windows": info["peak_windows"],
        "demand_timeline": info["demand_timeline"],
        "workload_summary": {
            "total": len(jobs),
            "fixed": len(jobs) - flex,
            "flexible": flex,
            "terminals": dict(Counter(job.terminal for job in jobs)),
            "directions": dict(Counter(job.leg for job in jobs)),
        },
        "basic": info,
        "buffered": delayed,
        "rules": asdict(rules),
        "timetable": timetable.version,
    }

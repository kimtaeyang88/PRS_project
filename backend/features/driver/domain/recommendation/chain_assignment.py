"""
<출고와 입고를 묶어 배정하는 규칙>

갈 기사가 없는 작업을 이미 추천한 작업과 묶어 기사 1명에게 배정

1. chain_unassigned
    - 갈 기사가 없는 작업을 출고 + 입고로 묶어 배정
2. split_chained / merge_chained
    - 묶은 배정을 나누고 다시 합치기
3. 내부 헬퍼
    - _rebuild : 기사별 일정을 정리해 추천표 만들기
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

from ..driver import ConfirmedAssignment, DriverAvailability
from ..enums import AssignReason, Leg
from ..job import BusyInterval, DriverJob, JobKey
from ..rules import PlanningRules
from ..service.assignment import (
    AssignmentPlan,
    Chain,
    Choice,
    RecommendedAssignment,
    build_plan,
    choose,
    gap_to_nearest,
)
from ..service.selection import JobCandidates
from .chaining import chain_fits, find_chain


# 갈 기사가 없는 작업을 묶어서 배정
def chain_unassigned(
    plan: AssignmentPlan,  # 현재 추천표
    jobs: Sequence[DriverJob],  # 배정할 작업
    candidates: Sequence[JobCandidates],  # 작업별 가능 기사
    drivers: Sequence[DriverAvailability],  # 기사 출근 정보 (근무 구간 확인용)
    rules: PlanningRules,  # 기준값
    confirmed: Sequence[ConfirmedAssignment] = (),  # 이미 확정된 배정
) -> AssignmentPlan:
    """
    갈 기사가 없는 작업을 이미 추천한 작업과 출고 + 입고로 묶어 기사 1명에게 배정

    - 두 작업에 모두 갈 수 있는 기사만 선택
    - 묶은 일정 전체(차고지 출발 ~ 복귀)가 그 기사의 근무 구간 하나 안에 들어야 함
    - 여러 방법이 있으면 배정이 적은 기사 → 여유가 긴 기사 → 목록 순서로 선택
    - 묶을 수 없는 작업은 배정하지 않은 상태로 유지
    """
    driver_ids = {c.job_key: c.driver_ids for c in candidates}
    by_id = {d.driver_id: d for d in drivers}
    jobs_by_key = {j.key: j for j in jobs}
    picked = {
        r.assignment.interval.job_key: (r.assignment, r.reason, r.comment)
        for r in plan.recommendations
    }
    chains: list[Chain] = []
    chained: set[JobKey] = set()
    unassigned = []

    for key in plan.unassigned_keys:
        # 1. 이미 추천한 작업과 묶을 수 있는 방법 찾기
        options = []
        for other_key in [k for k in picked if k not in chained]:
            pair = [jobs_by_key[key], jobs_by_key[other_key]]
            release, intake = pair if key.leg is Leg.RELEASE else reversed(pair)
            chain = find_chain(release, intake, rules)
            if chain is None:
                continue
            for driver_id in driver_ids[key]:
                if driver_id not in driver_ids[other_key]:
                    continue
                others = [c for c in confirmed if c.driver_id == driver_id]
                others += [
                    a
                    for k, (a, _, _) in picked.items()
                    if a.driver_id == driver_id and k != other_key
                ]
                windows = rules.job_windows(by_id[driver_id], release)
                if chain_fits(
                    chain, release.terminal, intake.terminal, others, rules, windows
                ):
                    block = BusyInterval(key, chain.start, chain.end)
                    gap = gap_to_nearest(block, others)
                    choice = Choice(
                        driver_id=driver_id,
                        interval=block,
                        job_count=len(others),
                        gap=timedelta.max if gap is None else gap,
                    )
                    options.append((choice, chain))
        if not options:
            unassigned.append(key)
            continue

        # 2. 가장 알맞은 기사에게 두 작업을 함께 배정
        choice, reason = choose([c for c, _ in options])
        chain = next(ch for c, ch in options if c is choice)
        for interval in chain.intervals:
            assignment = ConfirmedAssignment(
                choice.driver_id, jobs_by_key[interval.job_key].terminal, interval
            )
            picked[interval.job_key] = (assignment, reason, None)
            chained.add(interval.job_key)
        chains.append(chain)

    return _rebuild(list(picked.values()), unassigned, confirmed, chains)


# 묶은 배정 나누기
def split_chained(
    plan: AssignmentPlan,
) -> tuple[AssignmentPlan, tuple[RecommendedAssignment, ...]]:
    """
    기사를 바꿀 수 있는 배정과 묶어서 바꾸지 않을 배정으로 구분
    """
    keys = {k for c in plan.chains for k in (c.release_key, c.intake_key)}
    chained = tuple(
        r for r in plan.recommendations if r.assignment.interval.job_key in keys
    )
    free = tuple(r for r in plan.recommendations if r not in chained)
    return AssignmentPlan(free, plan.unassigned_keys), chained


# 묶은 배정 다시 합치기
def merge_chained(
    plan: AssignmentPlan,  # 묶은 배정을 뺀 추천표
    chained: Sequence[RecommendedAssignment],  # 묶은 배정
    chains: Sequence[Chain],  # 묶음 정보
    confirmed: Sequence[ConfirmedAssignment] = (),  # 이미 확정된 배정
) -> AssignmentPlan:
    """
    묶은 배정을 다시 넣고 여유 시간을 새로 계산
    """
    picked = [
        (r.assignment, r.reason, r.comment) for r in (*plan.recommendations, *chained)
    ]
    return _rebuild(picked, plan.unassigned_keys, confirmed, chains)


# 기사별 일정을 정리해 추천표 만들기
def _rebuild(
    picked: Sequence[tuple[ConfirmedAssignment, AssignReason, str | None]],
    unassigned: Sequence[JobKey],
    confirmed: Sequence[ConfirmedAssignment],
    chains: Sequence[Chain],
) -> AssignmentPlan:
    """
    확정 배정과 추천 배정을 합친 일정으로 추천표 완성

    - 묶은 출고와 입고는 이어서 하는 일이므로 서로의 여유 시간은 계산하지 않음
    """
    schedules: dict[str, list[ConfirmedAssignment]] = {}
    for assignment in (*confirmed, *(a for a, _, _ in picked)):
        schedules.setdefault(assignment.driver_id, []).append(assignment)
    plan = build_plan(picked, schedules, unassigned)

    pairs = {
        key: (c.release_key, c.intake_key)
        for c in chains
        for key in (c.release_key, c.intake_key)
    }
    recommendations = []
    for r in plan.recommendations:
        pair = pairs.get(r.assignment.interval.job_key)
        if pair:
            others = [
                s
                for s in schedules[r.assignment.driver_id]
                if s.interval.job_key not in pair
            ]
            r = replace(r, gap=gap_to_nearest(r.assignment.interval, others))
        recommendations.append(r)
    return AssignmentPlan(tuple(recommendations), plan.unassigned_keys, tuple(chains))

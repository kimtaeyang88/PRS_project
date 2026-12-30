"""
<에이전트 3 : 회사 차량 제안 규칙>

셔틀로 갈 기사가 없는 작업을 회사 차량으로 할 수 있는지 계산
회사 차량을 쓸지는 관리자가 결정

1. suggest_company_car
    - 회사 차량이 있으면 가능한 배정 찾기
2. apply_company_car
    - 관리자가 승인한 배정을 추천표에 추가
"""

from collections.abc import Collection, Sequence
from dataclasses import replace

from ...domain.driver import ConfirmedAssignment, DriverAvailability
from ...domain.enums import AssignReason
from ...domain.job import DriverJob, JobKey
from ...domain.selection.selection import select_candidates
from ...domain.service.assignment import RecommendedAssignment, recommend_assignments
from .chain_assignment import ChainedPlan, merge_chained
from .travel_times import FieldRules, Transport


# 회사 차량으로 가능한 배정 찾기
def suggest_company_car(
    plan: ChainedPlan,  # 현재 추천표
    jobs: Sequence[DriverJob],  # 배정할 작업
    drivers: Sequence[DriverAvailability],  # 기사 출근 정보
    rules: FieldRules,  # 기준값
    confirmed: Sequence[ConfirmedAssignment] = (),  # 이미 확정된 배정
    excluded_driver_ids: Collection[str] = (),  # 제외할 기사 (당일 결원 등)
) -> tuple[ConfirmedAssignment, ...]:
    """
    갈 기사가 없는 작업만 회사 차량 시간으로 다시 추천 (이미 추천한 배정은 유지)

    - 셔틀로는 못 가도 회사 차량으로는 갈 수 있으므로 가능 기사도 다시 선별
    """
    car_rules = replace(rules, transport=Transport.COMPANY_CAR)
    schedule = (*confirmed, *(r.assignment for r in plan.recommendations))
    unassigned = [j for j in jobs if j.key in plan.unassigned_keys]

    # 1. 회사 차량 시간으로 가능 기사 다시 선별
    candidates = select_candidates(
        unassigned, drivers, car_rules, schedule, excluded_driver_ids
    ).candidates

    # 2. 작업마다 기사 1명 추천
    result = recommend_assignments(unassigned, candidates, drivers, car_rules, schedule)
    return tuple(r.assignment for r in result.recommendations)


# 승인한 배정 추가하기
def apply_company_car(
    plan: ChainedPlan,  # 현재 추천표
    suggestions: Sequence[ConfirmedAssignment],  # 회사 차량이 있으면 가능한 배정
    approved: Collection[JobKey],  # 관리자가 회사 차량을 승인한 작업
    confirmed: Sequence[ConfirmedAssignment] = (),  # 이미 확정된 배정
) -> ChainedPlan:
    """
    승인한 작업만 추천표에 넣고 나머지는 배정하지 않은 상태로 유지
    """
    accepted = {
        s.interval.job_key: RecommendedAssignment(
            s, None, AssignReason.MANAGER_SELECTED, "회사 차량으로 이동"
        )
        for s in suggestions
        if s.interval.job_key in approved
    }
    remaining = tuple(k for k in plan.unassigned_keys if k not in accepted)
    return merge_chained(
        replace(plan, unassigned_keys=remaining),
        tuple(accepted.values()),
        plan.chains,
        confirmed,
    )

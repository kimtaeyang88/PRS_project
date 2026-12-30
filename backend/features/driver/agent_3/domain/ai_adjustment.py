"""
<에이전트 3 : AI 조정 규칙>

AI가 바꿀 수 있는 배정을 정하고, 바꾼 결과가 규칙에 맞는지 확인

1. AiStatus
    - AI 조정 결과 구분값
2. can_adjust / can_retry
    - AI에게 맡길 배정이 있는지 / 실패했을 때 다시 요청할지
3. adjustable_part
    - AI에게 맡길 배정만 고르기
4. apply_ai_choices
    - AI가 바꾼 내용을 확인하고 추천표에 반영
5. compare_plans
    - AI가 추천표를 바꿨는지 구분
"""

from collections.abc import Sequence
from enum import StrEnum

from ...domain.driver import ConfirmedAssignment, DriverAvailability
from ...domain.enums import AssignReason
from ...domain.job import DriverJob
from ...domain.rules import PlanningRules
from ...domain.selection.selection import JobCandidates
from ...domain.service.adjustment import DriverChoice, change_drivers
from ...domain.service.assignment import AssignmentPlan
from .chain_assignment import ChainedPlan, merge_chained, split_chained


# AI 조정이 어떻게 끝났는가
class AiStatus(StrEnum):
    OFF = "OFF"  # AI를 쓰지 않음 (규칙 추천만 사용)
    KEPT = "KEPT"  # AI가 확인했고 바꾸지 않음
    ADJUSTED = "ADJUSTED"  # AI가 조정함
    FAILED = "FAILED"  # AI 조정 실패로 규칙 추천 사용


# AI에게 맡길 배정이 있는지 확인
def can_adjust(plan: ChainedPlan) -> bool:
    """
    묶은 배정을 빼고도 추천한 배정이 남아 있으면 가능
    """
    free, _ = split_chained(plan)
    return bool(free.recommendations)


# 실패했을 때 다시 요청할지 확인
def can_retry(attempts: int, rules: PlanningRules) -> bool:
    """
    AI 조정 최대 시도 횟수보다 적게 시도했으면 가능
    """
    return attempts < rules.max_ai_attempts


# AI에게 맡길 배정 고르기
def adjustable_part(
    plan: ChainedPlan,  # 현재 추천표
    candidates: Sequence[JobCandidates],  # 작업별 가능 기사
) -> tuple[AssignmentPlan, tuple[JobCandidates, ...]]:
    """
    묶은 배정은 기사 1명이 이어서 해야 하므로 AI에게 맡기지 않음
    """
    free, chained = split_chained(plan)
    fixed = {r.assignment.interval.job_key for r in chained}
    return free, tuple(c for c in candidates if c.job_key not in fixed)


# AI가 바꾼 내용 반영하기
def apply_ai_choices(
    plan: ChainedPlan,  # 현재 추천표
    choices: Sequence[DriverChoice],  # AI가 바꾼 내용
    jobs: Sequence[DriverJob],  # 배정할 작업
    candidates: Sequence[JobCandidates],  # 작업별 가능 기사
    drivers: Sequence[DriverAvailability],  # 기사 출근 정보
    rules: PlanningRules,  # 기준값
    confirmed: Sequence[ConfirmedAssignment] = (),  # 이미 확정된 배정
) -> ChainedPlan:
    """
    바꾼 결과를 규칙으로 확인 (하나라도 어긋나면 InvalidPlan 발생)

    - 묶은 배정은 확정된 일정처럼 유지
    """
    free, chained = split_chained(plan)
    fixed = {r.assignment.interval.job_key for r in chained}
    changed = change_drivers(
        free,
        choices,
        AssignReason.AI_ADJUSTED,
        [j for j in jobs if j.key not in fixed],
        [c for c in candidates if c.job_key not in fixed],
        drivers,
        rules,
        (*confirmed, *(r.assignment for r in chained)),
    )
    return merge_chained(changed, chained, plan.chains, confirmed)


# AI가 추천표를 바꿨는지 구분
def compare_plans(before: ChainedPlan, after: ChainedPlan) -> AiStatus:
    """
    조정 전후 추천표가 같으면 KEPT, 다르면 ADJUSTED
    """
    return AiStatus.KEPT if after == before else AiStatus.ADJUSTED

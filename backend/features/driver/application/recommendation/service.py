"""
<기사 배치 추천 유스케이스 정의>

받은 정보를 도메인 규칙에 넘기고 결과를 반환
계산과 판단은 domain에 두고 여기서는 순서만 연결

1. RecommendationService
    1) recommend
        - ① 작업마다 1명 추천 → ② 남은 작업 묶기
    2) needs_ai
        - AI가 연결됐고, 맡길 배정이 있는지 확인
    3) can_retry
        - 도메인 규칙에 묻고 답을 전달
    4) adjust_with_ai
        - ① 맡길 배정 고르기 → ② AI에게 요청 → ③ 확인하고 반영
    5) suggest_company_car
        - 회사 차로 갈 수 있는 배정 찾기
    6) apply_company_car
        - 관리자가 승인한 배정 넣기
"""

from collections.abc import Collection, Sequence

from ...domain.driver import ConfirmedAssignment
from ...domain.job import JobKey
from ...domain.recommendation.ai_adjustment import (
    adjustable_part,
    apply_ai_choices,
    can_adjust,
    can_retry,
)
from ...domain.recommendation.chain_assignment import chain_unassigned
from ...domain.recommendation.company_car import apply_company_car, suggest_company_car
from ...domain.rules import PlanningRules
from ...domain.service.assignment import AssignmentPlan, recommend_assignments
from .ports import PlanAdjuster
from .results import RecommendationInput


class RecommendationService:
    """
    배치 추천 유스케이스 묶음
    """

    def __init__(
        self,
        rules: PlanningRules,  # 기준값
        adjuster: PlanAdjuster | None = None,  # AI 조정 (없으면 규칙 추천만 사용)
    ) -> None:
        self._rules = rules
        self._adjuster = adjuster

    def recommend(self, data: RecommendationInput) -> AssignmentPlan:
        """
        규칙으로 작업마다 보낼 기사 추천
        """
        # 1. 작업마다 기사 1명 추천
        plan = recommend_assignments(
            data.jobs, data.candidates, data.drivers, self._rules, data.confirmed
        )

        # 2. 갈 기사가 없는 작업은 출고 + 입고로 묶기
        return chain_unassigned(
            plan,
            data.jobs,
            data.candidates,
            data.drivers,
            self._rules,
            data.confirmed,
        )

    def needs_ai(self, plan: AssignmentPlan) -> bool:
        """
        AI가 연결되어 있고 맡길 배정이 있는지 확인
        """
        return self._adjuster is not None and can_adjust(plan)

    def can_retry(self, attempts: int) -> bool:
        """
        AI 조정을 다시 시도할 수 있는지 확인
        """
        return can_retry(attempts, self._rules)

    async def adjust_with_ai(
        self,
        data: RecommendationInput,
        plan: AssignmentPlan,
        problems: Sequence[str] = (),
    ) -> AssignmentPlan:
        """
        AI에게 조정을 요청하고 도메인 규칙으로 확인 (어긋나면 InvalidPlan 발생)
        """
        # 1. AI에게 맡길 배정 고르기
        free, candidates = adjustable_part(plan, data.candidates)

        # 2. AI에게 요청
        choices = await self._adjuster.adjust(free, candidates, problems)

        # 3. 바꾼 내용을 확인하고 반영
        return apply_ai_choices(
            plan,
            choices,
            data.jobs,
            data.candidates,
            data.drivers,
            self._rules,
            data.confirmed,
        )

    def suggest_company_car(
        self, data: RecommendationInput, plan: AssignmentPlan
    ) -> tuple[ConfirmedAssignment, ...]:
        """
        갈 기사가 없는 작업 중 회사 차량이 있으면 가능한 배정 찾기
        """
        return suggest_company_car(
            plan,
            data.jobs,
            data.drivers,
            self._rules,
            data.confirmed,
            data.excluded_driver_ids,
        )

    def apply_company_car(
        self,
        data: RecommendationInput,
        plan: AssignmentPlan,
        suggestions: Sequence[ConfirmedAssignment],
        approved: Collection[JobKey],
    ) -> AssignmentPlan:
        """
        관리자가 회사 차량을 승인한 배정을 추천표에 추가
        """
        return apply_company_car(plan, suggestions, approved, data.confirmed)

"""
<배치 추천 흐름의 노드 정의>

각 노드는 유스케이스를 호출하고 결과를 상태에 기록 (규칙은 domain에만 둠)

1. RecommendationNodes
    - recommend : 규칙으로 추천
    - ai_adjust : AI 조정 (실패하면 규칙 추천을 그대로 유지)
    - suggest_car : 회사 차량이 있으면 가능한 배정 찾기
    - ask_manager : 회사 차량을 쓸지 관리자에게 묻기 (HITL)
"""

import logging

from langgraph.types import interrupt

from ....application.recommendation.ports import PlanAdjustError
from ....application.recommendation.service import RecommendationService
from ....domain.recommendation.ai_adjustment import AiStatus, compare_plans
from ....domain.service.adjustment import InvalidPlan
from .state import RecommendationState

logger = logging.getLogger(__name__)


class RecommendationNodes:
    """
    배치 추천 흐름에서 실행하는 단계 묶음
    """

    def __init__(self, service: RecommendationService) -> None:
        self._service = service

    async def recommend(self, state: RecommendationState) -> dict:
        """
        규칙으로 배정 추천표 만들기
        """
        return {
            "plan": self._service.recommend(state["data"]),
            "ai_status": AiStatus.OFF,
            "ai_attempts": 0,
            "problems": (),
        }

    async def ai_adjust(self, state: RecommendationState) -> dict:
        """
        AI에게 조정을 부탁하고 결과 기록
        """
        before = state["plan"]
        attempts = state["ai_attempts"] + 1
        try:
            after = await self._service.adjust_with_ai(
                state["data"], before, state["problems"]
            )
        except (InvalidPlan, PlanAdjustError) as error:
            logger.warning("AI 배치 조정 실패 : %s", error)
            return {
                "ai_status": AiStatus.FAILED,
                "ai_attempts": attempts,
                "problems": getattr(error, "problems", (str(error),)),
            }
        return {
            "plan": after,
            "ai_status": compare_plans(before, after),
            "ai_attempts": attempts,
            "problems": (),
        }

    async def suggest_car(self, state: RecommendationState) -> dict:
        """
        갈 기사가 없는 작업을 회사 차량으로 할 수 있는지 확인
        """
        return {
            "car_suggestions": self._service.suggest_company_car(
                state["data"], state["plan"]
            )
        }

    async def ask_manager(self, state: RecommendationState) -> dict:
        """
        관리자가 답할 때까지 멈추고, 회사 차량을 승인한 작업 번호(JobKey) 목록을 받아 반영
        """
        suggestions = state["car_suggestions"]
        approved = interrupt(suggestions)
        return {
            "plan": self._service.apply_company_car(
                state["data"], state["plan"], suggestions, approved
            )
        }

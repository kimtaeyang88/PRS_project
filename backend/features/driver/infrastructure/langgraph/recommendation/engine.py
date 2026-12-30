"""
<배치 추천 흐름 실행>

LangGraph 그래프를 시작하고, 관리자가 답하면 멈춘 곳부터 이어서 실행

1. LangGraphRecommendationEngine
    - run : 추천 시작
    - resume : 관리자의 답을 받아 이어서 실행
"""

from collections.abc import Collection

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from ....application.recommendation.ports import NotWaitingError
from ....application.recommendation.results import (
    RecommendationInput,
    RecommendationProgress,
)
from ....application.recommendation.service import RecommendationService
from ....domain.job import JobKey
from .graph import build_recommendation_graph


class LangGraphRecommendationEngine:
    """
    RecommendationEngine 포트를 LangGraph로 구현
    """

    def __init__(
        self,
        service: RecommendationService,
        checkpointer: BaseCheckpointSaver,  # 멈춘 흐름을 보관하는 곳
    ) -> None:
        self._graph = build_recommendation_graph(service, checkpointer)

    async def run(
        self, run_id: str, data: RecommendationInput
    ) -> RecommendationProgress:
        """
        추천을 시작하고, 끝나거나 관리자의 답이 필요할 때까지 실행
        """
        return await self._invoke(run_id, {"data": data})

    async def resume(
        self, run_id: str, approved: Collection[JobKey]
    ) -> RecommendationProgress:
        """
        회사 차량을 승인한 작업을 받아 이어서 실행
        """
        state = await self._graph.aget_state(self._config(run_id))
        if not state.interrupts:
            raise NotWaitingError(f"{run_id} : 관리자의 답을 기다리는 추천이 없음")
        return await self._invoke(run_id, Command(resume=tuple(approved)))

    async def _invoke(
        self, run_id: str, request: dict | Command
    ) -> RecommendationProgress:
        """
        그래프를 실행하고 결과를 application에서 쓰는 형태로 변환
        """
        result = await self._graph.ainvoke(request, self._config(run_id))
        interrupts = result.get("__interrupt__", ())
        return RecommendationProgress(
            plan=result["plan"],
            ai_status=result["ai_status"],
            waiting_for=tuple(interrupts[0].value) if interrupts else (),
        )

    @staticmethod
    def _config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}

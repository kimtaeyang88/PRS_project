"""
<외부 기능 요청 형식(포트) 정의>

무엇을 부탁하고 무엇을 받을지만 정의
실제 AI 호출과 흐름 실행은 infrastructure에서 구현

1. PlanAdjustError
    - AI 응답을 받지 못한 오류
2. PlanAdjuster
    - AI에게 배치 조정 요청
3. NotWaitingError
    - 관리자의 답을 기다리지 않는데 답이 온 오류
4. RecommendationEngine
    - 추천 흐름을 시작하고, 관리자가 답하면 이어서 실행
"""

from collections.abc import Collection, Sequence
from typing import Protocol

from ...domain.job import JobKey
from ...domain.selection.selection import JobCandidates
from ...domain.service.adjustment import DriverChoice
from ...domain.service.assignment import AssignmentPlan
from .results import RecommendationInput, RecommendationProgress


class PlanAdjustError(Exception):
    """
    AI 응답을 받지 못했거나 읽을 수 없는 오류
    """


class PlanAdjuster(Protocol):
    """
    AI 배치 조정 (결과는 반드시 도메인 규칙으로 다시 확인)
    """

    async def adjust(
        self,
        plan: AssignmentPlan,
        candidates: Sequence[JobCandidates],
        problems: Sequence[str],
    ) -> list[DriverChoice]:
        """
        바꾸면 좋은 작업만 반환 (problems는 직전 시도가 규칙에 어긋난 이유)
        """
        ...


class NotWaitingError(Exception):
    """
    관리자의 답을 기다리는 추천이 없는 오류
    """


class RecommendationEngine(Protocol):
    """
    추천 흐름 실행 (run_id는 추천 1번을 구분하는 번호)
    """

    async def run(
        self, run_id: str, data: RecommendationInput
    ) -> RecommendationProgress:
        """
        추천을 시작하고, 끝나거나 관리자의 답이 필요할 때까지 실행
        """
        ...

    async def resume(
        self, run_id: str, approved: Collection[JobKey]
    ) -> RecommendationProgress:
        """
        회사 차량을 승인한 작업을 받아 이어서 실행 (빈 목록이면 모두 거절)
        """
        ...

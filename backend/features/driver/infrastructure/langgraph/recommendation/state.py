"""
<배치 추천 흐름의 상태 정의>

LangGraph 노드끼리 주고받는 값

1. RecommendationState
    - 시작할 때는 data만 넣으면 됨
"""

from typing import NotRequired, TypedDict

from ....application.recommendation.results import RecommendationInput
from ....domain.driver import ConfirmedAssignment
from ....domain.recommendation.ai_adjustment import AiStatus
from ....domain.recommendation.chain_assignment import ChainedPlan


class RecommendationState(TypedDict):
    data: RecommendationInput  # 작업, 가능 기사, 출근 정보, 확정 배정
    plan: NotRequired[ChainedPlan]  # 배정 추천표
    ai_status: NotRequired[AiStatus]  # AI 조정 결과
    ai_attempts: NotRequired[int]  # AI 조정 시도 횟수
    problems: NotRequired[tuple[str, ...]]  # 직전 AI 조정이 실패한 이유
    car_suggestions: NotRequired[tuple[ConfirmedAssignment, ...]]  # 회사 차량 제안

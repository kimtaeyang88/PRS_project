"""
<기사 배정 흐름의 상태 정의>

인원 예측 → 가능 기사 선별 → 배치 추천을 한 그래프로 이을 때 노드끼리 주고받는 값
시작할 때는 request만 넣으면 되고, 나머지는 노드가 채움

1. DispatchState
    - 기사 배정 흐름 전체의 상태 (배치 추천 키는 RecommendationState와 같은 이름)
"""

from typing import NotRequired, TypedDict

from features.driver.application.dispatch import DispatchRequest
from features.driver.application.recommendation.results import RecommendationInput
from features.driver.application.selection.handoff import (
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.domain.driver import ConfirmedAssignment
from features.driver.domain.headcount.headcount import Forecast
from features.driver.domain.recommendation.ai_adjustment import AiStatus
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.assignment import AssignmentPlan


class DispatchState(TypedDict):
    request: DispatchRequest  # 흐름 시작 요청 (식별자만)
    rules: NotRequired[
        PlanningRules
    ]  # 그날 기준값 (첫 노드가 만들고 선별과 추천이 같은 값을 씀)
    forecast: NotRequired[Forecast]  # 인원 예측 (당일 흐름은 없음)
    confirmed_headcount: NotRequired[int]  # 관리자가 확정한 인원
    selection_request: NotRequired[SelectionRequest]  # 가능 기사 선별 요청
    selection_handoff: NotRequired[
        SelectionHandoff
    ]  # 가능 기사 선별 결과 (입력 오류 포함)
    review_decision: NotRequired[str]  # 입력 오류를 본 관리자의 답 ("retry" / "cancel")
    # 아래는 배치 추천 흐름(RecommendationState)과 같은 키
    data: NotRequired[RecommendationInput]  # 선별 결과를 배치 추천 입력으로 바꾼 값
    plan: NotRequired[AssignmentPlan]  # 배정 추천표
    ai_status: NotRequired[AiStatus]  # AI 조정 결과
    ai_attempts: NotRequired[int]  # AI 조정 시도 횟수
    problems: NotRequired[tuple[str, ...]]  # 직전 AI 조정이 실패한 이유
    car_suggestions: NotRequired[tuple[ConfirmedAssignment, ...]]  # 회사 차량 제안
    warnings: NotRequired[tuple[str, ...]]  # 흐름은 계속하지만 알릴 것
    stale: NotRequired[bool]  # 승인 사이에 확정 일정이 바뀌어 결과를 버렸는지

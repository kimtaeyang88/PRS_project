"""
<배치 추천 흐름 연결>

recommend → ai_adjust → suggest_car → ask_manager → 끝

- 판단은 domain에 묻고 여기서는 답에 따라 다음 단계만 선택
- AI를 쓰지 않거나 바꿀 배정이 없으면 ai_adjust를 건너뜀
- 회사 차량 제안이 없으면 관리자에게 묻지 않고 끝

1. build_recommendation_graph
    - 노드를 연결해 실행할 수 있는 그래프 생성
"""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from ....application.recommendation.service import RecommendationService
from ....domain.recommendation.ai_adjustment import AiStatus
from .nodes import RecommendationNodes
from .state import RecommendationState


def build_recommendation_graph(
    service: RecommendationService,
    checkpointer: BaseCheckpointSaver | None = None,  # 관리자 답을 기다리는 동안 보관
) -> CompiledStateGraph:
    """
    노드와 연결 정의

    - 혼자 실행할 때는 checkpointer가 있어야 멈췄다가 이어갈 수 있음
    - 다른 에이전트의 그래프에 넣을 때는 바깥 그래프의 checkpointer를 사용
    """
    nodes = RecommendationNodes(service)

    def after_recommend(state: RecommendationState) -> str:
        return "ai_adjust" if service.needs_ai(state["plan"]) else "suggest_car"

    def after_ai(state: RecommendationState) -> str:
        failed = state["ai_status"] is AiStatus.FAILED
        retry = failed and service.can_retry(state["ai_attempts"])
        return "ai_adjust" if retry else "suggest_car"

    def after_suggest(state: RecommendationState) -> str:
        return "ask_manager" if state["car_suggestions"] else END

    graph = StateGraph(RecommendationState)
    graph.add_node("recommend", nodes.recommend)
    graph.add_node("ai_adjust", nodes.ai_adjust)
    graph.add_node("suggest_car", nodes.suggest_car)
    graph.add_node("ask_manager", nodes.ask_manager)

    graph.add_edge(START, "recommend")
    graph.add_conditional_edges(
        "recommend", after_recommend, ["ai_adjust", "suggest_car"]
    )
    graph.add_conditional_edges("ai_adjust", after_ai, ["ai_adjust", "suggest_car"])
    graph.add_conditional_edges("suggest_car", after_suggest, ["ask_manager", END])
    graph.add_edge("ask_manager", END)
    return graph.compile(checkpointer=checkpointer)

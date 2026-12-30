"""
<기사 배정 흐름 연결>

인원 예측 → 가능 기사 선별 → 배치 추천을 한 그래프에 이음 (서브그래프 없이 모든 노드를 한 그래프에 둠)

START → forecast_headcount → confirm_headcount(HITL) → select_drivers
      → [입력 오류가 있으면 review_input(HITL), retry면 select_drivers로, cancel이면 끝]
      → recommend → ai_adjust(반복) → suggest_company_car → approve_company_car(HITL) → 끝

- 당일(SAME_DAY) 흐름은 인원 예측 없이 START → select_drivers
- 판단은 노드와 domain에 묻고 여기서는 답에 따라 다음 단계만 선택
- AI를 쓰지 않거나 바꿀 배정이 없으면 ai_adjust를 건너뜀
- 회사 차량 제안이 없으면 관리자에게 묻지 않고 끝
- 노드 함수는 RecommendationNodes(recommendation/nodes.py)와 make_selection_node(selection/graph.py)를 재사용

1. build_dispatch_graph
    - 노드를 연결해 실행할 수 있는 그래프 생성
"""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from features.driver.application.dispatch import DispatchTrigger
from features.driver.domain.headcount.models import Timetable, TravelRules
from features.driver.domain.ports import (
    AssignmentRepository,
    DriverJobRepository,
    DriverRepository,
)
from features.driver.infrastructure.langgraph.nodes.headcount import HeadcountNodes
from features.driver.infrastructure.langgraph.nodes.recommendation import (
    RecommendationStepNodes,
    ServiceFactory,
)
from features.driver.infrastructure.langgraph.nodes.review import (
    CANCEL,
    ReviewNodes,
)
from features.driver.infrastructure.langgraph.nodes.selection import SelectionNodes
from features.driver.infrastructure.langgraph.state import DispatchState


def build_dispatch_graph(
    *,
    drivers: DriverRepository,
    assignments: AssignmentRepository,
    jobs: DriverJobRepository,
    travel_rules: TravelRules,  # 인원 예측의 평소 이동 기준
    timetable: Timetable,  # 터미널 간 셔틀 출발표
    make_service: ServiceFactory,  # 그날 기준값으로 배치 추천 서비스를 만드는 함수
    checkpointer: BaseCheckpointSaver | None = None,  # 사람의 답을 기다리는 동안 보관
) -> CompiledStateGraph:
    """
    노드와 연결 정의

    checkpointer가 있어야 멈췄다가 이어갈 수 있음
    """
    headcount = HeadcountNodes(jobs, travel_rules, timetable)
    selection = SelectionNodes(drivers, assignments, jobs)
    review = ReviewNodes()
    recommendation = RecommendationStepNodes(make_service, drivers, assignments, jobs)

    def at_start(state: DispatchState) -> str:
        same_day = state["request"].trigger is DispatchTrigger.SAME_DAY
        return "select_drivers" if same_day else "forecast_headcount"

    def after_select(state: DispatchState) -> str:
        return "recommend" if state["selection_handoff"].ok else "review_input"

    def after_review(state: DispatchState) -> str:
        return END if state["review_decision"] == CANCEL else "select_drivers"

    def after_recommend(state: DispatchState) -> str:
        return "ai_adjust" if recommendation.needs_ai(state) else "suggest_company_car"

    def after_ai(state: DispatchState) -> str:
        retry = recommendation.can_retry_ai(state)
        return "ai_adjust" if retry else "suggest_company_car"

    def after_suggest(state: DispatchState) -> str:
        return "approve_company_car" if state["car_suggestions"] else END

    graph = StateGraph(DispatchState)
    graph.add_node("forecast_headcount", headcount.forecast_headcount)
    graph.add_node("confirm_headcount", headcount.confirm_headcount)
    graph.add_node("select_drivers", selection.select_drivers)
    graph.add_node("review_input", review.review_input)
    graph.add_node("recommend", recommendation.recommend)
    graph.add_node("ai_adjust", recommendation.ai_adjust)
    graph.add_node("suggest_company_car", recommendation.suggest_company_car)
    graph.add_node("approve_company_car", recommendation.approve_company_car)

    graph.add_conditional_edges(
        START, at_start, ["forecast_headcount", "select_drivers"]
    )
    graph.add_edge("forecast_headcount", "confirm_headcount")
    graph.add_edge("confirm_headcount", "select_drivers")
    graph.add_conditional_edges(
        "select_drivers", after_select, ["recommend", "review_input"]
    )
    graph.add_conditional_edges("review_input", after_review, ["select_drivers", END])
    graph.add_conditional_edges(
        "recommend", after_recommend, ["ai_adjust", "suggest_company_car"]
    )
    graph.add_conditional_edges(
        "ai_adjust", after_ai, ["ai_adjust", "suggest_company_car"]
    )
    graph.add_conditional_edges(
        "suggest_company_car", after_suggest, ["approve_company_car", END]
    )
    graph.add_edge("approve_company_car", END)
    return graph.compile(checkpointer=checkpointer)

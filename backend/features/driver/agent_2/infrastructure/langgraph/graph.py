"""
<agent 2 LangGraph 노드와 그래프>

agent 2 노드 하나(START → agent2 → END)로 가능 기사 선별을 그래프에서 실행
agent 1 / agent 3와 잇는 것은 병합 때 정하며, 여기서는 agent 2 노드만 확인할 수 있게 둠
노드 이름과 상태 키는 팀 합의 전 임시

1. AGENT2_NODE
    - 그래프 안의 agent 2 노드 이름
2. make_agent2_node
    - 저장소와 기준값을 묶어 상태 → 상태 갱신인 비동기 노드를 만듦
3. build_agent2_graph
    - agent 2 노드 하나짜리 그래프를 compile해서 돌려줌
4. 내부 헬퍼
    - _missing_request : 요청이 없거나 타입이 다를 때 넘길 오류 데이터
"""

from collections.abc import Awaitable, Callable
from datetime import date

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from features.driver.agent_2.application.select_service import run_selection
from features.driver.agent_2.domain.entities import PlanningRules
from features.driver.agent_2.domain.handoff import (
    Agent2Handoff,
    Agent2Request,
    InputIssue,
    IssueCode,
)
from features.driver.agent_2.domain.ports import DriverJobRepository
from features.driver.agent_2.infrastructure.langgraph.state import Agent2GraphState
from features.driver.domain.ports import AssignmentRepository, DriverRepository

AGENT2_NODE = "agent2"  # 그래프 안의 agent 2 노드 이름


def _missing_request() -> Agent2Handoff:
    """
    agent2_request가 없거나 Agent2Request가 아닐 때 넘길 오류 데이터

    요청이 없으니 가맹점과 근무일을 알 수 없어 company_id는 빈 문자열, work_date는 date.min으로 채움
    (넘김 데이터의 두 필드가 필수라서이며, errors가 있으면 받는 쪽은 이 값을 쓰지 않음)
    """
    issue = InputIssue(
        IssueCode.INVALID_REQUEST,
        "agent2_request가 없거나 Agent2Request가 아닙니다.",
        "agent2_request",
    )
    return Agent2Handoff("", date.min, errors=(issue,))


def make_agent2_node(
    drivers: DriverRepository,
    assignments: AssignmentRepository,
    jobs: DriverJobRepository,
    rules: PlanningRules | None = None,
) -> Callable[[Agent2GraphState], Awaitable[Agent2GraphState]]:
    """
    agent 2 노드를 만듦: 상태의 agent2_request로 run_selection을 실행해 agent2_handoff만 돌려줌

    - 돌려주는 값은 {"agent2_handoff": ...} 하나뿐이라 다른 상태 키는 그대로 남음
    - 입력 오류는 run_selection과 같이 handoff.errors로 돌려줌 (그래프는 끝까지 감)
    - agent2_request가 없거나 Agent2Request가 아니면 INVALID_REQUEST 오류를 담아 돌려줌 (저장소는 조회하지 않음)
    - 저장소가 내는 ValueError / FileNotFoundError 말고 다른 예외는 run_selection과 같이 그대로 나감
    """

    async def agent2_node(state: Agent2GraphState) -> Agent2GraphState:
        request = state.get("agent2_request")
        if not isinstance(request, Agent2Request):
            return {"agent2_handoff": _missing_request()}
        handoff = await run_selection(request, drivers, assignments, jobs, rules)
        return {"agent2_handoff": handoff}

    return agent2_node


def build_agent2_graph(
    drivers: DriverRepository,
    assignments: AssignmentRepository,
    jobs: DriverJobRepository,
    rules: PlanningRules | None = None,
) -> CompiledStateGraph[Agent2GraphState, None, Agent2GraphState, Agent2GraphState]:
    """
    agent 2 노드 하나짜리 그래프(START → agent2 → END)를 compile해서 돌려줌

    - 돌려주는 값은 compile된 그래프(CompiledStateGraph, 상태 Agent2GraphState)
    사용: await graph.ainvoke({"agent2_request": Agent2Request(...)}) → 결과 상태의 "agent2_handoff"
    """
    graph = StateGraph(Agent2GraphState)
    graph.add_node(AGENT2_NODE, make_agent2_node(drivers, assignments, jobs, rules))
    graph.add_edge(START, AGENT2_NODE)
    graph.add_edge(AGENT2_NODE, END)
    return graph.compile()

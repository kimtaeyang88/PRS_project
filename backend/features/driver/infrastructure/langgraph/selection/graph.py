"""
<가능 기사 선별 LangGraph 노드>

가능 기사 선별을 그래프 노드(상태 → 상태 갱신)로 실행하는 함수를 만듦
노드를 잇는 그래프는 기사 배정 흐름(infrastructure/langgraph/graph.py)이 만듦
노드 이름과 상태 키는 팀 합의 전 임시

1. make_selection_node
    - 저장소와 기준값을 묶어 상태 → 상태 갱신인 비동기 노드를 만듦
2. 내부 헬퍼
    - _missing_request : 요청이 없거나 타입이 다를 때 넘길 오류 데이터
"""

from collections.abc import Awaitable, Callable
from datetime import date

from features.driver.application.selection.handoff import (
    InputIssue,
    IssueCode,
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.application.selection.select_service import run_selection
from features.driver.domain.ports import (
    AssignmentRepository,
    DriverJobRepository,
    DriverRepository,
)
from features.driver.domain.rules import PlanningRules
from features.driver.infrastructure.langgraph.selection.state import SelectionGraphState


def _missing_request() -> SelectionHandoff:
    """
    selection_request가 없거나 SelectionRequest가 아닐 때 넘길 오류 데이터

    요청이 없으니 가맹점과 근무일을 알 수 없어 company_id는 빈 문자열, work_date는 date.min으로 채움
    (넘김 데이터의 두 필드가 필수라서이며, errors가 있으면 받는 쪽은 이 값을 쓰지 않음)
    """
    issue = InputIssue(
        IssueCode.INVALID_REQUEST,
        "selection_request가 없거나 SelectionRequest가 아닙니다.",
        "selection_request",
    )
    return SelectionHandoff("", date.min, errors=(issue,))


def make_selection_node(
    drivers: DriverRepository,
    assignments: AssignmentRepository,
    jobs: DriverJobRepository,
    rules: PlanningRules | None = None,
) -> Callable[[SelectionGraphState], Awaitable[SelectionGraphState]]:
    """
    가능 기사 선별 노드를 만듦: 상태의 selection_request로 run_selection을 실행해 selection_handoff만 돌려줌

    - 돌려주는 값은 {"selection_handoff": ...} 하나뿐이라 다른 상태 키는 그대로 남음
    - 입력 오류는 run_selection과 같이 handoff.errors로 돌려줌 (그래프는 끝까지 감)
    - selection_request가 없거나 SelectionRequest가 아니면 INVALID_REQUEST 오류를 담아 돌려줌 (저장소는 조회하지 않음)
    - 저장소가 내는 ValueError / FileNotFoundError 말고 다른 예외는 run_selection과 같이 그대로 나감
    """

    async def selection_node(state: SelectionGraphState) -> SelectionGraphState:
        request = state.get("selection_request")
        if not isinstance(request, SelectionRequest):
            return {"selection_handoff": _missing_request()}
        handoff = await run_selection(request, drivers, assignments, jobs, rules)
        return {"selection_handoff": handoff}

    return selection_node

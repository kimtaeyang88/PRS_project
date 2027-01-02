"""
<기사 배정 흐름의 입력 오류 확인 노드>

가능 기사 선별이 입력 오류를 돌려주면 관리자에게 보여 주고 다시 할지 그만둘지 답을 받음

1. ReviewNodes
    - review_input : 입력 오류를 보여 주고 "retry" / "cancel"을 받음 (HITL)
2. parse_review
    - 재개 값 확인
"""

from langgraph.types import interrupt

from features.driver.infrastructure.langgraph.state import DispatchState

RETRY = "retry"  # 가능 기사 선별을 다시 함
CANCEL = "cancel"  # 흐름을 끝냄


def parse_review(answer: object) -> str:
    """
    재개 값 확인 ("retry" 또는 "cancel"만 받음)
    """
    if not isinstance(answer, str) or answer not in (RETRY, CANCEL):
        raise ValueError('입력 오류 확인의 답은 "retry" 또는 "cancel"이어야 합니다.')
    return answer


class ReviewNodes:
    """
    입력 오류 확인 단계의 노드 묶음
    """

    async def review_input(self, state: DispatchState) -> dict:
        """
        입력 오류 목록을 보여 주고 관리자의 답을 받을 때까지 멈춤
        """
        answer = interrupt(state["selection_handoff"].errors)
        return {"review_decision": parse_review(answer)}

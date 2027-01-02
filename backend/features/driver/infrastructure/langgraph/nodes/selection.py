"""
<기사 배정 흐름의 가능 기사 선별 노드>

기존 선별 노드(make_selection_node)를 감싸 흐름 요청에서 선별 요청을 만들고, 결과를 상태에 기록

1. SelectionNodes
    - select_drivers : 가능 기사 선별 (입력 오류는 errors로 상태에 담김)
2. 내부 헬퍼
    - _shortage_warning : 확정 인원보다 출근 가능 기사가 적을 때의 알림
"""

from features.driver.application.dispatch import to_selection_request
from features.driver.application.selection.handoff import SelectionHandoff
from features.driver.domain.ports import (
    AssignmentRepository,
    DriverJobRepository,
    DriverRepository,
)
from features.driver.infrastructure.langgraph.nodes.common import rules_of
from features.driver.infrastructure.langgraph.selection.graph import (
    make_selection_node,
)
from features.driver.infrastructure.langgraph.state import DispatchState


def _shortage_warning(
    handoff: SelectionHandoff, confirmed: int | None
) -> tuple[str, ...]:
    """
    출근 가능 기사 수가 확정 인원보다 적으면 알림 한 줄 (흐름은 계속)
    """
    if confirmed is None or not handoff.ok or handoff.available_count >= confirmed:
        return ()
    return (
        f"출근 가능한 기사 {handoff.available_count}명이 "
        f"확정 인원 {confirmed}명보다 적습니다.",
    )


class SelectionNodes:
    """
    가능 기사 선별 단계의 노드 묶음
    """

    def __init__(
        self,
        drivers: DriverRepository,
        assignments: AssignmentRepository,
        jobs: DriverJobRepository,
    ) -> None:
        self._drivers = drivers
        self._assignments = assignments
        self._jobs = jobs

    async def select_drivers(self, state: DispatchState) -> dict:
        """
        가능 기사 선별 (다시 선별해도 같은 키를 덮어써서 알림이 쌓이지 않음)

        - 당일 흐름은 인원 예측 없이 여기서 시작하므로 기준값도 없으면 여기서 만듦
        - 선별은 기존 노드(make_selection_node)에 맡김
        """
        rules = rules_of(state)
        selection_request = to_selection_request(state["request"])
        node = make_selection_node(self._drivers, self._assignments, self._jobs, rules)
        result = await node({"selection_request": selection_request})
        handoff = result["selection_handoff"]
        return {
            "rules": rules,
            "selection_request": selection_request,
            "selection_handoff": handoff,
            "warnings": _shortage_warning(handoff, state.get("confirmed_headcount")),
        }

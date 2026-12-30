"""
<기사 배정 흐름 노드가 같이 쓰는 도우미>

1. planning_rules
    - 흐름 요청의 도로 상황으로 그날 기준값을 만듦
2. rules_of
    - 상태에 기준값이 있으면 그대로, 없으면 요청으로 만들어 돌려줌
"""

from features.driver.application.dispatch import DispatchRequest
from features.driver.domain.rules import PlanningRules
from features.driver.infrastructure.langgraph.state import DispatchState


def planning_rules(request: DispatchRequest) -> PlanningRules:
    """
    그날 기준값 (숫자는 PlanningRules 기본값 그대로, 도로 상황만 요청을 따름)
    """
    return PlanningRules(traffic=request.traffic)


def rules_of(state: DispatchState) -> PlanningRules:
    """
    상태의 기준값 (첫 노드가 만든 값, 없으면 요청으로 만듦)
    """
    return state.get("rules") or planning_rules(state["request"])

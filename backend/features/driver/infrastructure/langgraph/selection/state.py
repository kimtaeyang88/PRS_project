"""
<agent 2 LangGraph 상태>

병합 때 제안할 상태 키, 팀 합의 전 임시
공통 상태(agent 1 / agent 3와 함께 쓰는 상태)가 정해지면 그쪽에 이 키를 옮기고 이 파일은 합의에 맞춰 바꾼다
agent 2는 아래 두 키만 읽고 쓰며 다른 키는 건드리지 않음

1. Agent2GraphState
    - agent 2 노드가 쓰는 상태 키 (입력 요청, 출력 넘김 데이터)
"""

from typing import TypedDict

from features.driver.application.selection.handoff import Agent2Handoff, Agent2Request


class Agent2GraphState(TypedDict, total=False):
    """
    병합 때 제안할 상태 키, 팀 합의 전 임시

    - agent2_request: agent 2 실행 요청 (식별자만, 입력은 agent 2가 저장소에서 다시 조회)
    - agent2_handoff: agent 2가 만든 선별 결과 (agent 3가 읽음, 입력 오류는 errors에 담김)
    """

    agent2_request: Agent2Request  # 입력
    agent2_handoff: Agent2Handoff  # 출력

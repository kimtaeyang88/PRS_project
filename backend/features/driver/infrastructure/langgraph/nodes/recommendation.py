"""
<기사 배정 흐름의 배치 추천 노드>

기존 배치 추천 노드(RecommendationNodes)를 감싸 선별 결과를 추천 입력으로 바꾸고 회사 차량 승인 노드를 더함
기준값(rules)은 흐름이 시작할 때 정해 상태에 있으므로, 추천 서비스는 상태의 기준값으로 호출마다 만듦

1. RecommendationStepNodes
    - recommend : 선별 결과를 추천 입력(data)으로 바꾸고 규칙으로 추천
    - ai_adjust : AI 조정 (기존 노드 그대로)
    - suggest_company_car : 회사 차량 제안 (기존 노드 그대로)
    - approve_company_car : 회사 차량 승인을 받고, 승인 사이에 확정 일정이 바뀌었으면 버리고 끝냄 (HITL)
    - needs_ai / can_retry_ai : 그래프의 갈림길에서 쓰는 판단
2. parse_approved
    - 재개 값(승인한 JobKey 목록) 확인
"""

from collections.abc import Callable, Collection

from langgraph.types import interrupt

from features.driver.application.dispatch import to_recommendation_input
from features.driver.application.recommendation.service import RecommendationService
from features.driver.application.selection.load_inputs import load_selection_inputs
from features.driver.domain.driver import ConfirmedAssignment
from features.driver.domain.job import JobKey
from features.driver.domain.ports import (
    AssignmentRepository,
    DriverJobRepository,
    DriverRepository,
)
from features.driver.domain.recommendation.ai_adjustment import AiStatus
from features.driver.domain.rules import PlanningRules
from features.driver.infrastructure.langgraph.nodes.common import rules_of
from features.driver.infrastructure.langgraph.recommendation.nodes import (
    RecommendationNodes,
)
from features.driver.infrastructure.langgraph.state import DispatchState

ServiceFactory = Callable[[PlanningRules], RecommendationService]


def parse_approved(answer: object) -> tuple[JobKey, ...]:
    """
    승인한 작업 키 목록 확인 (빈 목록이면 모두 거절, 문자열 등은 받지 않음)
    """
    if isinstance(answer, str | bytes | dict) or not isinstance(answer, Collection):
        raise ValueError("회사 차량 승인은 JobKey 목록이어야 합니다.")
    keys = tuple(answer)
    if not all(isinstance(key, JobKey) for key in keys):
        raise ValueError("회사 차량 승인은 JobKey 목록이어야 합니다.")
    return keys


class RecommendationStepNodes:
    """
    배치 추천 단계의 노드 묶음
    """

    def __init__(
        self,
        make_service: ServiceFactory,  # 기준값으로 추천 서비스를 만드는 함수 (AI 조정은 wiring이 정함)
        drivers: DriverRepository,
        assignments: AssignmentRepository,
        jobs: DriverJobRepository,
    ) -> None:
        self._make_service = make_service
        self._drivers = drivers
        self._assignments = assignments
        self._jobs = jobs

    def service(self, state: DispatchState) -> RecommendationService:
        """
        그날 기준값으로 만든 추천 서비스
        """
        return self._make_service(rules_of(state))

    def _nodes(self, state: DispatchState) -> RecommendationNodes:
        return RecommendationNodes(self.service(state))

    async def recommend(self, state: DispatchState) -> dict:
        """
        선별 결과를 추천 입력(data)으로 바꾸고 규칙으로 추천
        """
        data = to_recommendation_input(state["selection_handoff"])
        result = await self._nodes(state).recommend({"data": data})
        return {"data": data, **result}

    async def ai_adjust(self, state: DispatchState) -> dict:
        """
        AI 조정 (실패하면 규칙 추천 유지)
        """
        return await self._nodes(state).ai_adjust(state)

    async def suggest_company_car(self, state: DispatchState) -> dict:
        """
        갈 기사가 없는 작업을 회사 차량으로 할 수 있는지 확인
        """
        return await self._nodes(state).suggest_car(state)

    async def approve_company_car(self, state: DispatchState) -> dict:
        """
        회사 차량을 승인한 작업(JobKey 목록)을 받을 때까지 멈추고, 받으면 저장소의 확정 일정을 다시 확인

        - 확정 일정이 추천 때와 다르면 승인을 반영하지 않고 stale로 끝냄 (배정은 저장하지 않음)
        - 같으면 기존 ask_manager와 같이 승인한 배정을 추천표에 더함
        """
        suggestions = state["car_suggestions"]
        approved = parse_approved(interrupt(suggestions))
        data = state["data"]
        if await self._current_confirmed(state) != frozenset(data.confirmed):
            return {"stale": True}
        plan = self.service(state).apply_company_car(
            data, state["plan"], suggestions, approved
        )
        return {"plan": plan}

    async def _current_confirmed(
        self, state: DispatchState
    ) -> frozenset[ConfirmedAssignment]:
        """
        저장소의 지금 확정 일정 (선별한 작업 자신의 배정은 뺌, run_selection과 같은 기준)
        """
        handoff = state["selection_handoff"]
        inputs = await load_selection_inputs(
            self._drivers,
            self._assignments,
            self._jobs,
            handoff.company_id,
            handoff.work_date,
        )
        selecting = {job.key for job in handoff.jobs}
        return frozenset(
            c for c in inputs.confirmed if c.interval.job_key not in selecting
        )

    def needs_ai(self, state: DispatchState) -> bool:
        """
        AI 조정을 할 배정이 있는지 (AI가 연결되지 않았으면 False)
        """
        return self.service(state).needs_ai(state["plan"])

    def can_retry_ai(self, state: DispatchState) -> bool:
        """
        직전 AI 조정이 실패했고 다시 시도할 수 있는지
        """
        failed = state["ai_status"] is AiStatus.FAILED
        return failed and self.service(state).can_retry(state["ai_attempts"])

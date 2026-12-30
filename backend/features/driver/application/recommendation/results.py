"""
<배치 추천에 넣는 값과 결과 정의>

1. RecommendationInput
    - 에이전트 3이 받는 정보 (에이전트 2의 가능 기사 명단 포함)
2. RecommendationProgress
    - 추천 흐름이 끝났거나 멈췄을 때의 결과
"""

from dataclasses import dataclass

from ...domain.driver import ConfirmedAssignment, DriverAvailability
from ...domain.job import DriverJob
from ...domain.recommendation.ai_adjustment import AiStatus
from ...domain.recommendation.chain_assignment import ChainedPlan
from ...domain.selection.selection import JobCandidates


@dataclass(frozen=True)
class RecommendationInput:
    """
    하루치 배치 추천에 필요한 정보
    """

    jobs: tuple[DriverJob, ...]  # 배정할 작업
    candidates: tuple[JobCandidates, ...]  # 에이전트 2가 고른 가능 기사
    drivers: tuple[DriverAvailability, ...]  # 기사 출근 정보
    confirmed: tuple[ConfirmedAssignment, ...] = ()  # 이미 확정된 배정
    excluded_driver_ids: tuple[str, ...] = ()  # 제외할 기사 (당일 결원 등)


@dataclass(frozen=True)
class RecommendationProgress:
    """
    추천 흐름의 현재 결과
    """

    plan: ChainedPlan  # 배정 추천표
    ai_status: AiStatus  # AI 조정 결과
    # 관리자의 답을 기다리는 회사 차량 제안 (없으면 흐름이 끝난 상태)
    waiting_for: tuple[ConfirmedAssignment, ...] = ()

    @property
    def is_waiting(self) -> bool:
        """
        관리자의 답을 기다리는지 여부
        """
        return bool(self.waiting_for)

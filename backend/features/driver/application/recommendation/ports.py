"""
<외부 기능 요청 형식(포트) 정의>

무엇을 부탁하고 무엇을 받을지만 정의
실제 AI 호출과 흐름 실행은 infrastructure에서 구현

1. PlanAdjustError
    - AI 응답을 받지 못한 오류
2. PlanAdjuster
    - AI에게 배치 조정 요청
3. NotWaitingError
    - 관리자의 답을 기다리지 않는데 답이 온 오류
"""

from collections.abc import Sequence
from typing import Protocol

from ...domain.service.adjustment import DriverChoice
from ...domain.service.assignment import AssignmentPlan
from ...domain.service.selection import JobCandidates


class PlanAdjustError(Exception):
    """
    AI 응답을 받지 못했거나 읽을 수 없는 오류
    """


class PlanAdjuster(Protocol):
    """
    AI 배치 조정 (결과는 반드시 도메인 규칙으로 다시 확인)
    """

    async def adjust(
        self,
        plan: AssignmentPlan,
        candidates: Sequence[JobCandidates],
        problems: Sequence[str],
    ) -> list[DriverChoice]:
        """
        바꾸면 좋은 작업만 반환 (problems는 직전 시도가 규칙에 어긋난 이유)
        """
        ...


class NotWaitingError(Exception):
    """
    관리자의 답을 기다리는 추천이 없는 오류
    """

"""
<AI 배치 조정 구현>

규칙이 만든 추천표를 AI에게 보여주고 바꾸면 좋은 작업만 받음
고객 정보, 예약 번호, 기사 이름은 보내지 않음

1. LangChainPlanAdjuster
    - application/ports.py의 PlanAdjuster 구현
2. 내부 헬퍼
    - _hide_reservations : 거절된 이유의 예약 번호를 작업 번호로 바꾸기
"""

import json
from collections.abc import Sequence

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, Field

from ..application.recommendation.ports import PlanAdjustError
from ..domain.enums import Leg, Terminal
from ..domain.job import JobKey
from ..domain.rules import KST, PlanningRules
from ..domain.selection.selection import JobCandidates
from ..domain.service.adjustment import DriverChoice
from ..domain.service.assignment import AssignmentPlan

_INSTRUCTION = """
당신은 공항 주차 대행 업체의 기사 배치를 검토합니다.
규칙으로 만든 추천표에서 배정이 한 기사에게 몰렸거나 일정이 빡빡한 곳만 조정하세요.

- 각 작업의 candidates에 있는 기사만 선택합니다.
- 한 기사의 시간이 겹치면 안 됩니다. 같은 터미널은 {same}분, 다른 터미널은 {other}분 이상 비웁니다.
- 바꿀 필요가 없으면 changes를 빈 목록으로 답합니다.
- previous_problems가 있으면 같은 문제가 생기지 않게 합니다.
- reason은 관리자가 읽을 한국어 한 문장으로 씁니다.
"""


class _Change(BaseModel):
    job: int = Field(description="작업 번호")
    driver_id: str = Field(description="새로 보낼 기사 번호")
    reason: str = Field(description="바꾼 이유 한 문장")


class _Changes(BaseModel):
    changes: list[_Change]


# 거절된 이유에서 예약 번호 숨기기
def _hide_reservations(problems: Sequence[str], keys: Sequence[JobKey]) -> list[str]:
    """
    "예약 번호 입고 : 이유"를 "작업 0 : 이유"로 바꿈 (모르는 작업이면 이유만 남김)
    """
    numbers = {
        f"{k.reservation_id} {'입고' if k.leg is Leg.INTAKE else '출고'}": n
        for n, k in enumerate(keys)
    }
    hidden = []
    for problem in problems:
        name, _, why = problem.rpartition(" : ")
        hidden.append(f"작업 {numbers[name]} : {why}" if name in numbers else why)
    return hidden


class LangChainPlanAdjuster:
    """
    LangChain으로 호출하는 AI 배치 조정 (어느 회사의 AI를 쓸지는 밖에서 정함)
    """

    def __init__(self, llm: BaseChatModel, rules: PlanningRules) -> None:
        same = rules.gap(Terminal.T1, Terminal.T1)
        other = rules.gap(Terminal.T1, Terminal.T2)
        self._instruction = _INSTRUCTION.format(
            same=int(same.total_seconds() // 60), other=int(other.total_seconds() // 60)
        )
        self._llm = llm.with_structured_output(_Changes)

    async def adjust(
        self,
        plan: AssignmentPlan,
        candidates: Sequence[JobCandidates],
        problems: Sequence[str],
    ) -> list[DriverChoice]:
        # 1. 고객 정보와 예약 번호 없이 작업 번호와 시간만 전달
        driver_ids = {c.job_key: c.driver_ids for c in candidates}
        assignments = [r.assignment for r in plan.recommendations]
        jobs = [
            {
                "job": number,
                "driver_id": a.driver_id,
                "terminal": a.terminal.value,
                "start": f"{a.interval.start.astimezone(KST):%H:%M}",
                "end": f"{a.interval.end.astimezone(KST):%H:%M}",
                "candidates": driver_ids[a.interval.job_key],
            }
            for number, a in enumerate(assignments)
        ]
        keys = [a.interval.job_key for a in assignments]
        request = {
            "jobs": jobs,
            "previous_problems": _hide_reservations(problems, keys),
        }

        # 2. 네트워크, 인증, 응답 형식 오류를 모두 같은 실패로 처리
        try:
            result = await self._llm.ainvoke(
                [
                    ("system", self._instruction),
                    ("human", json.dumps(request, ensure_ascii=False)),
                ]
            )
            changes = result.changes
        except Exception as error:
            raise PlanAdjustError(f"AI 호출 실패 ({type(error).__name__})") from error

        # 3. 작업 번호를 실제 작업으로 변환
        if any(not 0 <= c.job < len(assignments) for c in changes):
            raise PlanAdjustError("AI가 없는 작업 번호를 답함")
        return [DriverChoice(keys[c.job], c.driver_id, c.reason) for c in changes]

"""
<기사 배정 흐름: 요청 / 진행 상황 / 흐름 엔진 포트 / 단계 사이 변환>

기사 배정은 인원 예측 → 가능 기사 선별 → 배치 추천 세 역할을 한 흐름으로 이어서 실행
세 역할 폴더(headcount / selection / recommendation)는 서로 import하지 않고, 이 파일만 세 폴더를 모두 알아서
앞 단계의 결과를 다음 단계의 입력으로 바꿔 줌

1. DispatchTrigger
    - 흐름을 시작한 이유 (전날 / 당일)
2. DispatchStage
    - 흐름이 멈춘 곳 (어느 질문에서 답을 기다리는지, 또는 끝)
3. DispatchRequest
    - 흐름 시작 요청 (실행 번호 + 식별자만)
4. DispatchProgress
    - 흐름이 멈췄거나 끝났을 때의 현재 상태
5. DispatchEngine
    - 흐름을 시작하고, 사람이 답하면 이어서 실행하는 포트
6. to_selection_request
    - 흐름 요청 → 가능 기사 선별 요청
7. to_recommendation_input
    - 가능 기사 선별 결과 → 배치 추천 입력
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Protocol

from features.driver.application.recommendation.ports import NotWaitingError
from features.driver.application.recommendation.results import RecommendationInput
from features.driver.application.selection.handoff import (
    InputIssue,
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.domain.enums import Traffic
from features.driver.domain.headcount.headcount import Forecast
from features.driver.domain.job import JobKey
from features.driver.domain.recommendation.ai_adjustment import AiStatus
from features.driver.domain.service.assignment import AssignmentPlan

__all__ = [
    "DispatchEngine",
    "DispatchProgress",
    "DispatchRequest",
    "DispatchStage",
    "DispatchTrigger",
    "NotWaitingError",
    "to_recommendation_input",
    "to_selection_request",
]


class DispatchTrigger(StrEnum):
    DAY_AHEAD = "DAY_AHEAD"  # 전날 : 인원 예측부터
    SAME_DAY = "SAME_DAY"  # 당일 : 인원 예측 없이 가능 기사 선별부터


class DispatchStage(StrEnum):
    """
    흐름이 멈춘 곳 (값은 그래프의 노드 이름과 같음)
    """

    CONFIRM_HEADCOUNT = "confirm_headcount"  # 관리자가 인원을 확정하기를 기다림
    REVIEW_INPUT = "review_input"  # 입력 오류를 보고 다시 할지 정하기를 기다림
    APPROVE_COMPANY_CAR = "approve_company_car"  # 회사 차량 승인을 기다림
    DONE = "DONE"  # 흐름이 끝남 (취소와 stale 포함)


@dataclass(frozen=True)
class DispatchRequest:
    """
    기사 배정 흐름 시작 요청 (식별자만, 입력은 각 단계가 저장소에서 읽음)

    run_id는 호출자가 실행마다 새로 만듦 (같은 run_id로 다시 시작하면 앞 실행을 덮어씀)
    """

    run_id: str  # 실행 1번을 구분하는 번호
    company_id: str  # 가맹점 식별자
    work_date: date  # 근무일
    trigger: DispatchTrigger  # 시작한 이유
    traffic: Traffic = Traffic.NORMAL  # 도로 상황
    excluded_driver_ids: frozenset[str] = frozenset()  # 제외할 기사 (당일 결원)
    # 당일 일부만 선별할 작업 (SAME_DAY에서만 의미 있음, None이면 그날 작업 전부)
    target_job_keys: frozenset[JobKey] | None = None

    def __post_init__(self) -> None:
        # set은 해시할 수 없어서 frozenset으로 바꿈 (선별 요청과 같은 처리)
        for name in ("excluded_driver_ids", "target_job_keys"):
            value = getattr(self, name)
            if isinstance(value, set):
                object.__setattr__(self, name, frozenset(value))
        if (
            self.trigger is DispatchTrigger.DAY_AHEAD
            and self.target_job_keys is not None
        ):
            # 전날 흐름은 그날 작업 전부를 예측하고 선별하므로 일부 대상을 줄 수 없음
            raise ValueError(
                "target_job_keys는 당일(SAME_DAY) 흐름에서만 쓸 수 있습니다."
            )


@dataclass(frozen=True)
class DispatchProgress:
    """
    흐름의 현재 상태 (멈췄거나 끝났을 때)

    - stage가 DONE이 아니면 waiting_for의 질문에 답해야 이어짐
      CONFIRM_HEADCOUNT : 예측 요약(dict), REVIEW_INPUT : 입력 오류 목록, APPROVE_COMPANY_CAR : 회사 차량 제안 목록
    - stale이면 승인 사이에 확정 일정이 바뀌어 결과를 버리고 끝낸 것 (plan은 승인 반영 전)
    """

    run_id: str
    stage: DispatchStage
    forecast: Forecast | None = None  # 인원 예측 (당일 흐름은 없음)
    plan: AssignmentPlan | None = (
        None  # 배정 추천표 (배치 추천 전에 멈추거나 끝나면 없음)
    )
    ai_status: AiStatus | None = None
    waiting_for: object = None  # 멈춘 질문의 내용 (interrupt 값)
    warnings: tuple[str, ...] = ()
    errors: tuple[InputIssue, ...] = ()  # 가능 기사 선별의 입력 오류
    stale: bool = False

    @property
    def is_waiting(self) -> bool:
        """
        사람의 답을 기다리는지 여부
        """
        return self.stage is not DispatchStage.DONE


class DispatchEngine(Protocol):
    """
    기사 배정 흐름 실행 (run_id는 흐름 1번을 구분하는 번호)

    기다리는 질문이 없는데 resume하면 NotWaitingError
    """

    async def run(self, request: DispatchRequest) -> DispatchProgress:
        """
        흐름을 시작하고, 끝나거나 사람의 답이 필요할 때까지 실행
        """
        ...

    async def resume(
        self, run_id: str, answer: int | str | Collection[JobKey]
    ) -> DispatchProgress:
        """
        멈춘 질문에 답하고 이어서 실행
        - CONFIRM_HEADCOUNT : int (확정 인원)
        - REVIEW_INPUT : "retry" 또는 "cancel"
        - APPROVE_COMPANY_CAR : 승인한 JobKey 목록 (빈 목록이면 모두 거절)
        """
        ...


def to_selection_request(request: DispatchRequest) -> SelectionRequest:
    """
    흐름 요청을 가능 기사 선별 요청으로 바꿈

    target_job_keys는 그대로 넘김 (DispatchRequest가 전날 흐름에는 못 담게 막음)
    """
    return SelectionRequest(
        company_id=request.company_id,
        work_date=request.work_date,
        excluded_driver_ids=request.excluded_driver_ids,
        target_job_keys=request.target_job_keys,
    )


def to_recommendation_input(handoff: SelectionHandoff) -> RecommendationInput:
    """
    가능 기사 선별 결과를 배치 추천 입력으로 바꿈 (값은 그대로 옮기고 가능 기사가 0명인 작업도 남김)

    제외 기사는 정렬해 튜플로 넘김 (집합 순서에 따라 결과가 달라지지 않게)
    """
    return RecommendationInput(
        jobs=handoff.jobs,
        candidates=handoff.candidates,
        drivers=handoff.availability,
        confirmed=handoff.confirmed,
        excluded_driver_ids=tuple(sorted(handoff.excluded_driver_ids)),
    )

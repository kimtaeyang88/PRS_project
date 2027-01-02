"""
<기사 배정 흐름 실행>

LangGraph 그래프를 시작하고, 관리자가 답하면 멈춘 곳부터 이어서 실행

1. LangGraphDispatchEngine
    - run : 흐름 시작
    - resume : 멈춘 질문에 대한 답을 받아 이어서 실행
2. 내부 헬퍼
    - _check_answer : 멈춘 곳에 맞는 답인지 확인 (그래프를 건드리기 전에 거절)
    - _progress : 그래프 결과를 application에서 쓰는 DispatchProgress로 변환
"""

from collections.abc import Callable, Collection, Sequence

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from features.driver.application.dispatch import (
    DispatchProgress,
    DispatchRequest,
    DispatchStage,
    NotWaitingError,
)
from features.driver.domain.job import JobKey
from features.driver.infrastructure.langgraph.nodes.headcount import parse_headcount
from features.driver.infrastructure.langgraph.nodes.recommendation import (
    parse_approved,
)
from features.driver.infrastructure.langgraph.nodes.review import parse_review
from features.driver.infrastructure.langgraph.recommendation.checkpoint import (
    restore_tuples,
)

# 실행 기록 등을 받는 콜백 (목록 그대로, 또는 run_id마다 목록을 만들어 주는 함수)
Callbacks = (
    Sequence[BaseCallbackHandler] | Callable[[str], Sequence[BaseCallbackHandler]]
)


def _check_answer(stage: DispatchStage, answer: object) -> object:
    """
    멈춘 곳에 맞는 답인지 확인하고 재개 값으로 바꿈 (맞지 않으면 ValueError)

    그래프에 넘기기 전에 거르므로 잘못된 답은 멈춘 흐름을 건드리지 않음
    """
    if stage is DispatchStage.CONFIRM_HEADCOUNT:
        return parse_headcount(answer)
    if stage is DispatchStage.REVIEW_INPUT:
        return parse_review(answer)
    return parse_approved(answer)


class LangGraphDispatchEngine:
    """
    DispatchEngine 포트를 LangGraph로 구현 (thread_id = run_id)
    """

    def __init__(
        self,
        graph: CompiledStateGraph,  # build_dispatch_graph로 만든, 보관소(checkpointer)가 있는 그래프
        callbacks: Callbacks = (),  # 실행 기록 등 (없으면 빈 목록, 함수면 run_id마다 호출해 받음)
    ) -> None:
        self._graph = graph
        self._callbacks = callbacks

    async def run(self, request: DispatchRequest) -> DispatchProgress:
        """
        흐름을 시작하고, 끝나거나 관리자의 답이 필요할 때까지 실행

        run_id는 실행마다 새로 만들어야 하므로 이미 쓴 run_id는 ValueError (앞 실행의 상태가 섞이지 않게)
        """
        snapshot = await self._graph.aget_state(self._config(request.run_id))
        if snapshot.created_at is not None:
            raise ValueError(
                f"{request.run_id} : 이미 쓴 run_id (실행마다 새로 만들어야 함)"
            )
        return await self._invoke(request.run_id, {"request": request})

    async def resume(
        self, run_id: str, answer: int | str | Collection[JobKey]
    ) -> DispatchProgress:
        """
        멈춘 질문에 답하고 이어서 실행

        - 기다리는 질문이 없으면 NotWaitingError
        - 멈춘 곳에 맞지 않는 답은 ValueError (흐름은 그대로 멈춰 있음)
        """
        snapshot = await self._graph.aget_state(self._config(run_id))
        if not snapshot.interrupts:
            raise NotWaitingError(f"{run_id} : 답을 기다리는 기사 배정이 없음")
        stage = DispatchStage(snapshot.next[0])
        return await self._invoke(run_id, Command(resume=_check_answer(stage, answer)))

    async def _invoke(self, run_id: str, request: dict | Command) -> DispatchProgress:
        """
        그래프를 실행하고 결과를 application에서 쓰는 형태로 변환
        """
        config = self._config(run_id)
        result = await self._graph.ainvoke(request, config)
        snapshot = await self._graph.aget_state(config)
        return self._progress(run_id, result, snapshot)

    @staticmethod
    def _progress(run_id: str, result: dict, snapshot) -> DispatchProgress:
        interrupts = result.get("__interrupt__", ())
        handoff = result.get("selection_handoff")
        waiting = tuple(snapshot.next) if interrupts else ()
        waiting_for = restore_tuples(interrupts[0].value) if interrupts else None
        return DispatchProgress(
            run_id=run_id,
            stage=DispatchStage(waiting[0]) if waiting else DispatchStage.DONE,
            forecast=result.get("forecast"),
            plan=restore_tuples(result.get("plan")),
            ai_status=result.get("ai_status"),
            waiting_for=waiting_for,
            warnings=tuple(result.get("warnings", ())),
            errors=tuple(handoff.errors) if handoff else (),
            stale=result.get("stale", False),
        )

    def _config(self, run_id: str) -> dict:
        callbacks = (
            self._callbacks(run_id) if callable(self._callbacks) else self._callbacks
        )
        return {
            "configurable": {"thread_id": run_id},
            "callbacks": list(callbacks),
        }

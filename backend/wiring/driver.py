"""기사 배정 흐름(인원 예측 → 가능 기사 선별 → 배치 추천)의 저장소, 추천 서비스, 체크포인터, 실행 기록을 연결합니다."""

import logging
import os
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from features.driver.application.dispatch import DispatchEngine
from features.driver.application.recommendation.ports import PlanAdjuster
from features.driver.application.recommendation.service import RecommendationService
from features.driver.domain.headcount.models import TravelRules
from features.driver.domain.headcount.timetable import timetable
from features.driver.infrastructure.json_store import JsonStore
from features.driver.infrastructure.langgraph.engine import (
    Callbacks,
    LangGraphDispatchEngine,
)
from features.driver.infrastructure.langgraph.graph import build_dispatch_graph
from features.driver.infrastructure.langgraph.recommendation.checkpoint import (
    create_serializer,
)
from shared.environment import load_environment
from shared.observability.langfuse import (
    create_callback_handler,
    langfuse_client_from_env,
)

_log = logging.getLogger(__name__)

# 실행 기록에서 가릴 항목 이름 (이름 그대로 나온 값만 가림, 무엇을 가릴지는 정책 확정 전 임시)
_PRIVATE_KEYS = frozenset({"name", "phone", "memo", "reservation_id"})
_MASKED = "[masked]"


def mask_private(*, data: object, **_: object) -> object:
    """실행 기록의 입력·출력에서 개인 정보 항목(이름, 전화번호, 메모, 예약 번호)의 값을 가립니다."""
    if isinstance(data, dict):
        return {
            key: _MASKED if key in _PRIVATE_KEYS else mask_private(data=value)
            for key, value in data.items()
        }
    if isinstance(data, list | tuple):
        return [mask_private(data=value) for value in data]
    return data


def _langfuse_callbacks() -> Callbacks:
    """환경 변수에 키가 있으면 run_id마다 실행 기록 콜백을 만들고, 없거나 쓸 수 없으면 기록하지 않습니다."""
    try:
        client = langfuse_client_from_env(mask=mask_private)
    except (ImportError, ValueError, RuntimeError, OSError):
        # 키가 있어도 주소 등이 잘못이면 흐름은 기록 없이 돌립니다. (키 값은 남기지 않음)
        _log.warning("driver.langfuse_unavailable no_callbacks")
        return ()
    if client is None:
        return ()
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    return lambda run_id: [create_callback_handler(run_id, public_key=public_key)]


def create_dispatch_engine(
    *,
    data_dir: Path,
    adjuster: PlanAdjuster | None = None,
    travel_rules: TravelRules | None = None,
    callbacks: Callbacks | None = None,
) -> DispatchEngine:
    """
    JSON 폴더(임시 저장소)를 읽는 기사 배정 흐름 엔진을 만듭니다.

    - adjuster가 없으면 AI 조정 없이 규칙 추천만 합니다.
    - callbacks를 주지 않으면 환경 변수의 Langfuse 키로 실행 기록을 만들고, 키가 없으면 기록하지 않습니다.
    - 체크포인터는 메모리라서 프로세스를 다시 시작하면 멈춘 흐름은 사라집니다.
    """
    load_environment()
    store = JsonStore(data_dir)
    graph = build_dispatch_graph(
        drivers=store,
        assignments=store,
        jobs=store,
        travel_rules=travel_rules or TravelRules(),
        timetable=timetable(),
        make_service=lambda rules: RecommendationService(rules, adjuster),
        checkpointer=InMemorySaver(serde=create_serializer()),
    )
    return LangGraphDispatchEngine(
        graph, _langfuse_callbacks() if callbacks is None else callbacks
    )

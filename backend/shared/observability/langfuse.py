"""
<Langfuse 연결 공통>

메시지 감사 기록과 기사 배정 흐름이 같은 방식으로 Langfuse 클라이언트를 만들고 쓰도록 모아 둠
langfuse는 선택 의존성(observability)이라 함수 안에서 import하며, 키 값은 코드·로그에 남기지 않음

1. create_langfuse_client
    - 주소와 두 키를 확인해 클라이언트 생성 (입력·출력 가림 함수는 클라이언트에 주입)
2. langfuse_client_from_env
    - 환경 변수의 주소와 키로 클라이언트 생성 (키가 없으면 None)
3. trace_id_of
    - 실행 번호(run_id)를 Langfuse trace ID로 바꿈
4. create_callback_handler
    - LangChain / LangGraph 실행 기록용 콜백 (trace ID = run_id)

가림 함수(mask)는 클라이언트 단위라서 같은 공개 키의 클라이언트는 프로세스에서 하나만 쓰이고,
먼저 만든 쪽의 가림 함수가 다른 쪽 기록에도 적용됨
"""

import os
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler

_HEX_TRACE_ID = re.compile(r"[0-9a-f]{32}")

# 가림 함수 : 키워드 인자 data(직렬화된 입력·출력)를 받아 가린 값을 돌려줌
MaskFunction = Callable[..., Any]


def create_langfuse_client(
    *,
    base_url: str,
    public_key: str,
    secret_key: str,
    mask: MaskFunction | None = None,
) -> "Langfuse":
    """
    HTTPS 주소와 두 키를 확인해 Langfuse 클라이언트를 만듦 (잘못되면 ValueError)

    다른 라이브러리가 자동 수집한 AI 입력은 내보내지 않음 (Langfuse가 만든 기록만 내보냄)
    """
    url = urlsplit(base_url)
    if not (
        url.scheme == "https"
        and url.hostname
        and url.username is None
        and not url.query
        and not url.fragment
        and public_key
        and secret_key
    ):
        raise ValueError("Langfuse HTTPS 주소와 두 키를 확인하세요.")

    from langfuse import Langfuse, is_langfuse_span

    return Langfuse(
        base_url=base_url.rstrip("/"),
        public_key=public_key,
        secret_key=secret_key,
        should_export_span=is_langfuse_span,
        timeout=3,
        mask=mask,
    )


def langfuse_client_from_env(*, mask: MaskFunction | None = None) -> "Langfuse | None":
    """
    환경 변수(LANGFUSE_BASE_URL, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY)로 클라이언트를 만듦

    두 키 중 하나라도 없으면 None (기록을 쓰지 않음), 키가 있는데 주소가 잘못이면 ValueError
    """
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    if not public_key or not secret_key:
        return None
    return create_langfuse_client(
        base_url=os.getenv("LANGFUSE_BASE_URL", "").strip(),
        public_key=public_key,
        secret_key=secret_key,
        mask=mask,
    )


def trace_id_of(run_id: str) -> str:
    """
    실행 번호를 Langfuse trace ID(소문자 16진수 32자)로 바꿈

    이미 그 형식이면 그대로, 아니면 실행 번호로 늘 같은 ID를 만듦 (멈췄다 이어가도 한 trace에 쌓임)
    """
    if _HEX_TRACE_ID.fullmatch(run_id):
        return run_id
    from langfuse import Langfuse

    return Langfuse.create_trace_id(seed=run_id)


def create_callback_handler(
    run_id: str, *, public_key: str | None = None
) -> "CallbackHandler":
    """
    LangChain / LangGraph 실행 기록용 콜백 (trace ID = run_id)

    실행(run / resume)마다 새로 만들어 쓰며, 같은 run_id면 같은 trace에 이어서 쌓임
    """
    from langfuse.langchain import CallbackHandler

    return CallbackHandler(
        public_key=public_key, trace_context={"trace_id": trace_id_of(run_id)}
    )

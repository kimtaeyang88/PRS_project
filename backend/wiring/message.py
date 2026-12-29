# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""업체별 서비스명과 예약 완료 템플릿, 감사 기록을 연결합니다."""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from features.message import MessageService
from features.message.application.ports import AuditSink
from features.message.infrastructure.audit import JsonlAudit, LangfuseAudit
from features.message.infrastructure.catalog import load_confirmation
from features.message.presentation.dependencies import provide_message_service
from shared.environment import load_environment


def _audit_limit(name: str, default: int, *, minimum: int = 1) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        limit = int(value)
        if limit >= minimum:
            return limit
    except ValueError:
        pass
    logging.getLogger(__name__).warning(
        "message.audit.invalid_setting key=%s default=%s", name, default
    )
    return default


def _audit_sinks() -> tuple[AuditSink, ...]:
    path = os.getenv("MESSAGE_AUDIT_PATH") or "~/.local/share/prs-message/audit.jsonl"
    local = JsonlAudit(
        Path(path).expanduser(),
        max_bytes=_audit_limit(
            "MESSAGE_AUDIT_MAX_BYTES", JsonlAudit.DEFAULT_MAX_BYTES, minimum=1024
        ),
        backup_count=_audit_limit(
            "MESSAGE_AUDIT_BACKUP_COUNT", JsonlAudit.DEFAULT_BACKUP_COUNT
        ),
        retention_days=_audit_limit(
            "MESSAGE_AUDIT_RETENTION_DAYS", JsonlAudit.DEFAULT_RETENTION_DAYS
        ),
    )
    if os.getenv("MESSAGE_LANGFUSE_ENABLED", "").lower() != "true":
        return (local,)
    try:
        remote = LangfuseAudit(
            base_url=os.getenv("LANGFUSE_BASE_URL", "").strip(),
            public_key=os.getenv("LANGFUSE_PUBLIC_KEY", "").strip(),
            secret_key=os.getenv("LANGFUSE_SECRET_KEY", "").strip(),
        )
    except (ImportError, ValueError, RuntimeError, OSError):
        logging.getLogger(__name__).warning(
            "message.audit.langfuse_unavailable local_only"
        )
        return (local,)
    return local, remote


def create_message_service(*, company_names: dict[str, str]) -> MessageService:
    """예약 이벤트로 전달받는 두 글자 업체 코드에 서비스명을 연결합니다."""
    load_environment()
    return MessageService(
        load_confirmation(), company_names, audit_sinks=_audit_sinks()
    )


def wire_message(app: FastAPI, *, company_names: dict[str, str]) -> None:
    """FastAPI 앱 조립 시 한 번 호출해 서비스와 종료 처리를 연결합니다."""
    service = create_message_service(company_names=company_names)
    app.dependency_overrides[provide_message_service] = lambda: service
    existing_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        try:
            async with existing_lifespan(application) as state:
                yield state
        finally:
            await run_in_threadpool(service.flush_audit)

    app.router.lifespan_context = lifespan

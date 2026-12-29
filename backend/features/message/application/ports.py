# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""예약 데이터나 예외 원문을 받지 않는 감사 기록 경계."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class Outcome(StrEnum):
    STARTED = "started"
    INVALID_INPUT = "invalid_input"
    UNKNOWN_COMPANY = "unknown_company"
    RENDER_FAILED = "render_failed"
    GENERATED = "generated"


@dataclass(frozen=True, slots=True)
class AuditRecord:
    run_id: str
    attempt_id: str
    occurred_at: str
    outcome: Outcome
    template_code: str
    action: str = "message.confirmation.generate"


class AuditSink(Protocol):
    def write(self, record: AuditRecord) -> None: ...
    def flush(self) -> None: ...

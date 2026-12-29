# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""예약 완료 메시지 생성 전용 서비스. 고객 문구는 저장하거나 발송하지 않습니다."""

import logging
from datetime import UTC, datetime
from typing import TypedDict
from uuid import UUID, uuid4

from pydantic import TypeAdapter

from ..domain.models import CompanyCode, Confirmation, Label
from ..domain.templates import ConfirmationTemplate
from .ports import AuditRecord, AuditSink, Outcome

_log = logging.getLogger(__name__)
_Names = TypeAdapter(dict[CompanyCode, Label])


class MessageResult(TypedDict):
    template_code: str
    recipient_id: str
    title: str
    body: str


class MessageService:
    def __init__(
        self,
        template: ConfirmationTemplate,
        company_names: dict[str, str],
        *,
        audit_sinks: tuple[AuditSink, ...] = (),
    ):
        self._audit_sinks = audit_sinks
        self._template = template
        self._names = _Names.validate_python(company_names, strict=True)
        if any(not name.strip() for name in self._names.values()):
            raise ValueError("업체 서비스명은 비울 수 없습니다.")

    def generate_confirmation(
        self, payload: dict, *, run_id: UUID | None = None
    ) -> MessageResult:
        """상위 실행 ID를 공유해도 호출별 시도 ID는 매번 새로 만듭니다."""
        if run_id is None:
            run_id = uuid4()
        if not isinstance(run_id, UUID) or not run_id.int:
            raise ValueError("run_id에는 0이 아닌 실행 UUID가 필요합니다.")
        attempt_id = uuid4().hex

        def record(outcome: Outcome) -> None:
            entry = AuditRecord(
                run_id=run_id.hex,
                attempt_id=attempt_id,
                occurred_at=datetime.now(UTC).isoformat(),
                outcome=outcome,
                template_code=self._template.code,
            )
            for sink in self._audit_sinks:
                try:
                    sink.write(entry)
                except Exception as exc:  # 기록기 오류와 업무 처리를 격리합니다.
                    _log.warning(
                        "message.audit.write_failed sink=%s run_id=%s outcome=%s errno=%s",
                        type(sink).__name__,
                        entry.run_id,
                        outcome,
                        exc.errno if isinstance(exc, OSError) else None,
                    )

        record(Outcome.STARTED)
        failure = Outcome.INVALID_INPUT
        try:
            event = Confirmation.model_validate(payload)
            failure = Outcome.UNKNOWN_COMPANY
            service_name = self._names.get(event.company_code)
            if service_name is None:
                raise ValueError("전달된 업체 코드에 해당하는 업체 설정이 없습니다.")
            failure = Outcome.RENDER_FAILED
            title, body = self._template.render(event, service_name)
        except Exception:
            record(failure)
            raise
        record(Outcome.GENERATED)
        return MessageResult(
            template_code=self._template.code,
            recipient_id=event.recipient_id,
            title=title,
            body=body,
        )

    def flush_audit(self) -> None:
        """단발 실행 종료 시 전송 대기 중인 기록을 비웁니다."""
        for sink in self._audit_sinks:
            try:
                sink.flush()
            except Exception:  # 다른 기록기의 종료 처리를 보장합니다.
                _log.warning("message.audit.flush_failed sink=%s", type(sink).__name__)

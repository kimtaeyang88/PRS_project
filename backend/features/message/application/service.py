# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""예약 완료 메시지 생성 전용 서비스. 저장이나 발송을 수행하지 않습니다."""

from typing import TypedDict

from pydantic import TypeAdapter

from ..domain.models import CompanyCode, Confirmation, Label
from ..domain.templates import ConfirmationTemplate

_Names = TypeAdapter(dict[CompanyCode, Label])


class MessageResult(TypedDict):
    template_code: str
    recipient_id: str
    title: str
    body: str


class MessageService:
    def __init__(self, template: ConfirmationTemplate, company_names: dict[str, str]):
        self._template = template
        self._names = _Names.validate_python(company_names, strict=True)
        if any(not name.strip() for name in self._names.values()):
            raise ValueError("업체 서비스명은 비울 수 없습니다.")

    def generate_confirmation(self, payload: dict) -> MessageResult:
        """확정 이벤트를 검증하고 고객에게 표시할 제목과 본문을 만듭니다."""
        event = Confirmation.model_validate(payload)
        service_name = self._names.get(event.company_code)
        if service_name is None:
            raise ValueError("전달된 업체 코드에 해당하는 업체 설정이 없습니다.")
        title, body = self._template.render(event, service_name)
        return MessageResult(
            template_code=self._template.code,
            recipient_id=event.recipient_id,
            title=title,
            body=body,
        )

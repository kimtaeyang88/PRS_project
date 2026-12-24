# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""업체별 서비스명과 예약 완료 템플릿을 연결합니다."""

from features.message import MessageService
from features.message.infrastructure.catalog import load_confirmation
from features.message.presentation.dependencies import provide_message_service


def create_message_service(*, company_names: dict[str, str]) -> MessageService:
    """예약 이벤트로 전달받는 두 글자 업체 코드에 서비스명을 연결합니다. 예시 {"AA": "차부탁해 실습"}."""
    return MessageService(load_confirmation(), company_names)


def wire_message(app, *, company_names: dict[str, str]) -> None:
    service = create_message_service(company_names=company_names)
    app.dependency_overrides[provide_message_service] = lambda: service

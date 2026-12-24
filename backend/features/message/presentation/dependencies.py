# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""HTTP 연동 시 wiring에서 서비스로 교체할 의존성입니다."""

from ..application.service import MessageService


def provide_message_service() -> MessageService:
    raise NotImplementedError("메시지 서비스가 연결되지 않았습니다.")

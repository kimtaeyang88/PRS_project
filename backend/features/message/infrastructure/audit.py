# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""메시지 생성 감사 기록. 로컬 JSONL과 선택적 Langfuse 이벤트."""

import json
import os
import stat
from contextvars import Context
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit

from ..application.ports import AuditRecord, Outcome


class JsonlAudit:
    def __init__(self, path: Path):
        self.path = path

    def write(self, record: AuditRecord) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        line = (json.dumps(asdict(record), ensure_ascii=False) + "\n").encode()
        # 로컬 파일에 한 줄씩 단일 append. 다른 사용자가 읽는 파일은 거부합니다.
        flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.path, flags | getattr(os, "O_NONBLOCK", 0), 0o600)
        try:
            mode = os.fstat(fd).st_mode
            if not stat.S_ISREG(mode) or mode & 0o077:
                raise PermissionError("전용 감사 파일이 필요합니다.")
            if os.write(fd, line) != len(line):
                raise OSError("감사 기록 쓰기가 중단되었습니다.")
        finally:
            os.close(fd)

    def flush(self) -> None:
        # 매번 쓰고 닫으므로 대기 중인 애플리케이션 버퍼가 없습니다.
        pass


class LangfuseAudit:
    def __init__(self, *, base_url: str, public_key: str, secret_key: str):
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

        from langfuse import Langfuse
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.sampling import ALWAYS_ON

        self._client = Langfuse(
            base_url=base_url.rstrip("/"),
            public_key=public_key,
            secret_key=secret_key,
            tracer_provider=TracerProvider(
                resource=Resource({"service.name": "prs-message"}), sampler=ALWAYS_ON
            ),
            timeout=3,
        )

    def write(self, record: AuditRecord) -> None:
        # 상위 요청의 사용자·세션·baggage·예외를 암묵적으로 전파하지 않습니다.
        failed = record.outcome not in (Outcome.STARTED, Outcome.GENERATED)
        Context().run(
            self._client.create_event,
            trace_context={"trace_id": record.run_id},
            name=f"{record.action}.{record.outcome}",
            level="ERROR" if failed else "DEFAULT",
            status_message=record.outcome.value,
            metadata=asdict(record),
        )

    def flush(self) -> None:
        self._client.flush()

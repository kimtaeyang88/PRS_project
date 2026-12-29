# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""메시지 생성 감사 기록. 로컬 JSONL과 선택적 Langfuse 이벤트."""

import json
import logging
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import Context
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from ..application.ports import AuditRecord, Outcome

_log = logging.getLogger(__name__)


def _private_file(info: os.stat_result) -> bool:
    return (
        stat.S_ISREG(info.st_mode)
        and not info.st_mode & 0o077
        and info.st_nlink == 1
        and info.st_uid == os.geteuid()
    )


@contextmanager
def _open_private(path: Path) -> Iterator[int]:
    flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags, 0o600)
    try:
        if not _private_file(os.fstat(fd)):
            raise PermissionError("전용 감사 파일이 필요합니다.")
        yield fd
    finally:
        os.close(fd)


class JsonlAudit:
    """동일한 로컬 경로를 공유하는 프로세스의 순환과 쓰기를 직렬화합니다."""

    DEFAULT_MAX_BYTES = 10 * 1024 * 1024
    DEFAULT_BACKUP_COUNT = 7
    DEFAULT_RETENTION_DAYS = 7

    def __init__(
        self,
        path: Path,
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        backup_count: int = DEFAULT_BACKUP_COUNT,
        retention_days: int = DEFAULT_RETENTION_DAYS,
    ):
        if min(max_bytes, backup_count, retention_days) < 1:
            raise ValueError("감사 파일 제한값은 양수여야 합니다.")
        self.path = path
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.retention_days = retention_days
        self._archive_name = re.compile(
            re.escape(path.name) + r"\.\d{8}T\d{12}Z\.[0-9a-f]{32}\.bak"
        )

    def write(self, record: AuditRecord) -> None:
        from fcntl import LOCK_EX, flock

        line = (json.dumps(asdict(record), ensure_ascii=False) + "\n").encode()
        if len(line) > self.max_bytes:
            raise ValueError("감사 기록 한 건이 파일 크기 제한을 초과합니다.")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # 순환 중에도 모든 워커가 같은 파일을 잠그도록 별도 경로를 사용합니다.
        with _open_private(self.path.with_name(self.path.name + ".lock")) as lock:
            flock(lock, LOCK_EX)
            self._rotate_if_needed(datetime.now(UTC), len(line))
            with _open_private(self.path) as fd:
                previous_size = os.fstat(fd).st_size
                if os.write(fd, line) != len(line):
                    # 디스크 부족 등으로 잘린 줄이 다음 JSON 기록과 섞이지 않게 합니다.
                    os.ftruncate(fd, previous_size)
                    raise OSError("감사 기록 쓰기가 중단되었습니다.")

    def _rotate_if_needed(self, now: datetime, size: int) -> None:
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            self._prune(now)
            return
        if not _private_file(info):
            raise PermissionError("전용 감사 파일이 필요합니다.")
        modified = datetime.fromtimestamp(info.st_mtime, UTC)
        if info.st_size and (
            modified.date() < now.date() or info.st_size + size > self.max_bytes
        ):
            # 파일 시스템의 수정 시각 정밀도가 낮아도 같은 날의 순환 순서를 유지합니다.
            name = f"{self.path.name}.{now:%Y%m%dT%H%M%S%fZ}.{uuid4().hex}.bak"
            self.path.rename(self.path.with_name(name))
            self._prune(now)

    def _prune(self, now: datetime) -> None:
        try:
            archives = []
            for path in self.path.parent.iterdir():
                if self._archive_name.fullmatch(path.name):
                    info = path.lstat()
                    if _private_file(info):
                        archives.append((path, info.st_mtime))
            retained = 0
            for path, mtime in sorted(archives, reverse=True):
                age = now - datetime.fromtimestamp(mtime, UTC)
                if retained < self.backup_count and age.days < self.retention_days:
                    retained += 1
                    continue
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    _log.warning("message.audit.prune_failed errno=%s", exc.errno)
        except OSError as exc:
            _log.warning("message.audit.prune_failed errno=%s", exc.errno)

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

        # 전역 추적 설정을 공유하면 다른 기능의 AI 입력까지 전송될 수 있습니다.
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

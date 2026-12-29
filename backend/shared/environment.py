# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""실행 디렉터리와 관계없이 저장소 루트의 환경 설정을 읽습니다."""

import logging
from pathlib import Path

from dotenv import load_dotenv

_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def load_environment() -> None:
    """프로세스에 이미 설정된 값이 .env보다 우선합니다."""
    try:
        load_dotenv(dotenv_path=_ENV_FILE, override=False)
    except (OSError, UnicodeError):
        logging.getLogger(__name__).warning("environment.dotenv_unavailable")

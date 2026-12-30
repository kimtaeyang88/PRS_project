"""가맹점 코드 규칙: 영문 대문자 2자리(AA~ZZ). 모든 기능 영역이 같은 규칙을 쓴다."""

import re
from typing import Annotated

from pydantic import Field

_COMPANY_CODE = re.compile(r"[A-Z]{2}")

# pydantic 모델 필드용 타입. 규칙에 맞지 않으면 검증 오류가 난다.
CompanyCode = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]


def is_company_code(value: object) -> bool:
    """문자열이 가맹점 코드 규칙(영문 대문자 2자리)에 맞는지 돌려준다."""
    return isinstance(value, str) and _COMPANY_CODE.fullmatch(value) is not None

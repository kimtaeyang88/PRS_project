# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""예약 완료 안내의 치환 코드와 고객 문구를 검증합니다."""

import re
from typing import Literal, Self

from pydantic import model_validator

from .models import Confirmation, StrictModel

_MARKER = re.compile(r"\{([가-힣]+)\}")


def _check_fields(text: str, expected: set[str]) -> None:
    rest = _MARKER.sub("", text)
    if "{" in rest or "}" in rest or set(_MARKER.findall(text)) != expected:
        raise ValueError("예약 완료 템플릿의 치환 코드를 확인하세요.")


def _display(value: str) -> str:
    return value[:16].replace("T", " ") + " (한국 시간)"


class ConfirmationTemplate(StrictModel):
    code: Literal["CHA-02"]
    event_type: Literal["RESERVATION_CONFIRMED"]
    heading: str
    body: str
    optional_after: str
    optional_lines: list[str]

    @model_validator(mode="after")
    def check_template(self) -> Self:
        _check_fields(self.heading, {"서비스명"})
        _check_fields(self.body, {"예약번호", "차량맡기는시각"})
        if self.body.splitlines().count(self.optional_after) != 1:
            raise ValueError("출차 시각을 표시할 위치를 확인하세요.")
        _check_fields(self.optional_after, {"차량맡기는시각"})
        _check_fields("\n".join(self.optional_lines), {"차량찾는시각"})
        return self

    def render(self, event: Confirmation, service_name: str) -> tuple[str, str]:
        values = {
            "서비스명": service_name,
            "예약번호": event.reservation_code,
            "차량맡기는시각": _display(event.variables.intake_at),
        }
        lines = self.body.splitlines()
        if event.variables.release_at:
            values["차량찾는시각"] = _display(event.variables.release_at)
            index = lines.index(self.optional_after) + 1
            lines[index:index] = self.optional_lines

        # 검증한 치환 코드만 한 번씩 바꿉니다.
        def fill(text: str) -> str:
            return _MARKER.sub(lambda match: values[match[1]], text)

        return fill(self.heading), fill("\n".join(lines))

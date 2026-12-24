# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""서비스를 조립할 때 패키지에 포함된 예약 완료 템플릿을 읽습니다."""

from importlib.resources import files

from pydantic import TypeAdapter

from ..domain.templates import ConfirmationTemplate


def load_confirmation() -> ConfirmationTemplate:
    path = files(__package__).joinpath("resources", "template_catalog.json")
    catalog = TypeAdapter(list[ConfirmationTemplate]).validate_json(path.read_bytes())
    if len(catalog) != 1:
        raise ValueError("예약 완료 템플릿은 한 건이어야 합니다.")
    return catalog[0]

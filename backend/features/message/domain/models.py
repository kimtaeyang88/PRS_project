# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""예약 도메인이 입금 확인과 확정 저장을 마친 후 전달하는 이벤트."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def normalize_uuid(value: str) -> str:
    # 내부 예약 ID의 대소문자와 하이픈 표기를 통일합니다.
    return str(UUID(value))


# 예약 도메인에서 전달한 UUID의 두 표기 형식을 허용합니다.
ReservationID = Annotated[
    str,
    Field(
        pattern=r"^(?:[0-9A-Fa-f]{32}|[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})$"
    ),
    AfterValidator(normalize_uuid),
]


def _confirmed(value: bool) -> bool:
    if not value:
        raise ValueError("입금 확인과 예약 확정 저장이 모두 필요합니다.")
    return value


def _valid_time(value: str) -> str:
    # 정규식으로는 구분할 수 없는 잘못된 날짜와 시각도 거릅니다.
    datetime.fromisoformat(value)
    return value


Confirmed = Annotated[bool, AfterValidator(_confirmed)]
LocalTime = Annotated[
    str,
    Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+09:00$"),
    AfterValidator(_valid_time),
]
Label = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[^\r\n\t{}]+$")]


CompanyCode = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        str_strip_whitespace=True,
        revalidate_instances="always",
    )


class ConfirmationData(StrictModel):
    intake_at: LocalTime
    release_at: LocalTime | None = None
    # 예약에서 전달될 수 있지만 확정 안내에는 표시하지 않는 항목입니다.
    customer_name: Label | None = None
    handoff_location: Label | None = None

    @model_validator(mode="after")
    def time_order(self) -> Self:
        if self.release_at and self.release_at <= self.intake_at:
            raise ValueError("출차 예정 일시는 입고 이후여야 합니다.")
        return self


class Confirmation(StrictModel):
    event_type: Literal["RESERVATION_CONFIRMED"]
    event_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,96}$")
    reservation_id: ReservationID
    # 예약번호는 안내문에 표시만 합니다. 발급 규칙과 업체 소속은 예약 도메인에서 확인합니다.
    reservation_code: Label
    company_code: CompanyCode
    reservation_version: int = Field(ge=1, le=2_147_483_647)
    # 호출자가 전달한 내부 수신자 식별자를 결과에 그대로 사용합니다.
    recipient_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,96}$")
    saved: Confirmed
    payment_confirmed: Confirmed
    variables: ConfirmationData

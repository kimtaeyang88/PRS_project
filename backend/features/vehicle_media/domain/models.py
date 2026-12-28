"""입고 촬영 자료 한 건. 원본 파일 경로나 파일 본문은 읽지 않는다."""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator


class Stage(StrEnum):
    HANDOVER = "HANDOVER"  # 고객 차량 인수
    GARAGE = "GARAGE"  # 차고지 입고


type MediaKind = Literal["VIDEO", "IMAGE"]
type Target = Literal["EXTERIOR", "FRONT", "REAR", "LEFT", "RIGHT", "DASHBOARD"]
type PreviewState = Literal["PROCESSING", "READY", "FAILED"]


class MediaRecord(BaseModel):
    """저장소 조회 결과. 한 장에 여러 방향이 담기거나 분류가 없을 수 있다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    company_id: UUID
    reservation_id: UUID
    media_id: UUID
    stage: Stage
    kind: MediaKind
    covers: tuple[Target, ...] = ()
    captured_at: AwareDatetime | None = None
    received_at: AwareDatetime
    state: Literal["ACTIVE", "REPLACED", "TRASHED", "PURGED", "ARCHIVED"]
    preview_state: PreviewState

    @field_validator("covers")
    @classmethod
    def unique_targets(cls, targets: tuple[Target, ...]) -> tuple[Target, ...]:
        if len(set(targets)) != len(targets):
            raise ValueError("한 자료의 촬영 대상은 중복될 수 없습니다.")
        return targets

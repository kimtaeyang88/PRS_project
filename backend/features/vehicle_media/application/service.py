"""관리자 예약 상세용 촬영 자료 목록을 구성한다."""

from uuid import UUID

from pydantic import AwareDatetime, BaseModel

from ..domain.models import MediaKind, PreviewState, Stage, Target
from ..domain.ports import MediaReader
from .ports import ReservationAccess


class ReservationUnavailable(Exception):
    """예약 존재 여부를 공개하지 않고 접근을 거절한다."""


class MediaScopeViolationError(RuntimeError):
    """저장소가 요청한 회사 또는 예약의 범위를 벗어난 자료를 반환했다."""


class DuplicateMediaIdError(RuntimeError):
    """저장소가 같은 촬영 자료를 여러 행으로 반환했다."""


class MediaItem(BaseModel, frozen=True, extra="forbid"):
    """화면에 공개할 필드만 선언한다. 내부 저장 모델이 확장돼도 응답은 유지된다."""

    media_id: UUID
    kind: MediaKind
    covers: tuple[Target, ...]
    captured_at: AwareDatetime | None
    received_at: AwareDatetime
    preview_state: PreviewState


class MediaGroup(BaseModel, frozen=True, extra="forbid"):
    stage: Stage
    items: tuple[MediaItem, ...]


class MediaList(BaseModel, frozen=True, extra="forbid"):
    reservation_id: UUID
    groups: tuple[MediaGroup, ...]


class MediaQueryService:
    def __init__(self, access: ReservationAccess, reader: MediaReader):
        self._access = access
        self._reader = reader

    async def list_for_reservation(
        self, actor_id: UUID, reservation_id: UUID
    ) -> MediaList:
        """권한을 먼저 확인하고 인수, 차고지 순으로 빈 그룹까지 반환한다."""
        company_id = await self._access.authorized_company(
            actor_id=actor_id, reservation_id=reservation_id
        )
        if company_id is None:
            raise ReservationUnavailable

        records = await self._reader.list_for_reservation(
            company_id=company_id, reservation_id=reservation_id
        )
        groups: dict[Stage, list[MediaItem]] = {stage: [] for stage in Stage}
        seen: set[UUID] = set()
        for record in records:
            # 저장소 구현이 잘못된 경우에도 타사·타 예약 자료가 노출되지 않게 한다.
            if (
                record.company_id != company_id
                or record.reservation_id != reservation_id
            ):
                raise MediaScopeViolationError
            if record.media_id in seen:
                raise DuplicateMediaIdError
            seen.add(record.media_id)
            if record.state == "ACTIVE":
                item = MediaItem.model_validate(record, from_attributes=True)
                groups[record.stage].append(item)

        # 촬영 시각은 없거나 기기 시계가 틀릴 수 있다. 동시 수신은 ID로 정렬한다.
        for items in groups.values():
            items.sort(key=lambda item: (item.received_at, item.media_id))

        result = tuple(
            MediaGroup(stage=stage, items=tuple(items))
            for stage, items in groups.items()
        )
        return MediaList(reservation_id=reservation_id, groups=result)

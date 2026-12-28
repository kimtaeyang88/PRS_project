"""촬영 자료가 어디에 저장되든 조회에 필요한 조건은 동일하다."""

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from .models import MediaRecord


class MediaReader(Protocol):
    async def list_for_reservation(
        self, *, company_id: UUID, reservation_id: UUID
    ) -> Sequence[MediaRecord]:
        """회사와 예약이 일치하는 자료를 ID당 한 건씩 반환한다. 실패는 예외로 전파한다."""
        ...

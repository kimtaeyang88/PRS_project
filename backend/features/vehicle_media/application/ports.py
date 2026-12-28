"""사진 서비스에서 필요한 예약 열람 권한 조회 계약."""

from typing import Protocol
from uuid import UUID


class ReservationAccess(Protocol):
    async def authorized_company(
        self, *, actor_id: UUID, reservation_id: UUID
    ) -> UUID | None:
        """인증된 관리자가 열람 가능한 예약이면 소속 회사 ID, 미존재·거부는 None."""
        ...

"""로컬 설명용 예제. 예약 권한과 촬영 자료만 메모리로 대체한다."""

import argparse
import asyncio
from uuid import UUID

from features.vehicle_media import MediaQueryService, ReservationUnavailable
from features.vehicle_media.domain.models import MediaRecord

ADMIN = UUID(int=1)
COMPANY = UUID(int=2)
TODAY = UUID(int=3)
PREVIOUS = UUID(int=4)
EMPTY = UUID(int=5)
OTHER_COMPANY = UUID(int=6)
OTHER_BOOKING = UUID(int=7)


class ExampleAccess:
    async def authorized_company(
        self, *, actor_id: UUID, reservation_id: UUID
    ) -> UUID | None:
        if actor_id == ADMIN and reservation_id in (TODAY, PREVIOUS, EMPTY):
            return COMPANY
        return None


def record(number: int, **changes: object) -> MediaRecord:
    fields = {
        "company_id": COMPANY,
        "reservation_id": TODAY,
        "media_id": UUID(int=number),
        "stage": "GARAGE",
        "kind": "IMAGE",
        "state": "ACTIVE",
        "received_at": "2026-12-24T11:20:00+09:00",
        "preview_state": "READY",
    }
    return MediaRecord.model_validate(fields | changes)


class ExampleReader:
    # 같은 차량의 두 예약, 휴지통 자료, 타사 자료를 한 곳에 섞어 둔다.
    rows = (
        record(11, covers=["FRONT", "LEFT"]),
        record(12, covers=["RIGHT"]),
        record(13, covers=["REAR"]),
        record(14, covers=["DASHBOARD"], preview_state="PROCESSING"),
        record(15, state="TRASHED"),
        record(
            10,
            stage="HANDOVER",
            kind="VIDEO",
            covers=["EXTERIOR"],
            captured_at="2026-12-24T10:30:00+09:00",
            received_at="2026-12-24T10:32:00+09:00",
        ),
        record(16, reservation_id=PREVIOUS, received_at="2026-12-23T11:20:00+09:00"),
        record(17, company_id=OTHER_COMPANY, reservation_id=OTHER_BOOKING),
    )

    async def list_for_reservation(
        self, *, company_id: UUID, reservation_id: UUID
    ) -> list[MediaRecord]:
        return [
            row
            for row in self.rows
            if row.company_id == company_id and row.reservation_id == reservation_id
        ]


if __name__ == "__main__":
    cases = {
        "today": TODAY,
        "previous": PREVIOUS,
        "empty": EMPTY,
        "denied": OTHER_BOOKING,
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=cases, nargs="?", default="today")
    booking = cases[parser.parse_args().case]
    service = MediaQueryService(ExampleAccess(), ExampleReader())
    try:
        result = asyncio.run(service.list_for_reservation(ADMIN, booking))
    except ReservationUnavailable:
        print("이 예약의 촬영 자료를 조회할 수 없습니다.")
    else:
        print(result.model_dump_json(indent=2))

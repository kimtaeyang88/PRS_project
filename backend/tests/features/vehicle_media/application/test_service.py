from unittest import IsolatedAsyncioTestCase
from unittest.mock import create_autospec
from uuid import UUID

from pydantic import ValidationError

from features.vehicle_media import (
    DuplicateMediaIdError,
    MediaQueryService,
    MediaScopeViolationError,
    ReservationUnavailable,
)
from features.vehicle_media.application.ports import ReservationAccess
from features.vehicle_media.domain.ports import MediaReader
from tests.features.vehicle_media.example import (
    ADMIN,
    COMPANY,
    EMPTY,
    OTHER_BOOKING,
    PREVIOUS,
    TODAY,
    ExampleAccess,
    ExampleReader,
    record,
)


class MediaQueryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.access = create_autospec(ReservationAccess, instance=True)
        self.access.authorized_company.return_value = COMPANY
        self.reader = create_autospec(MediaReader, instance=True)
        self.reader.list_for_reservation.return_value = []
        self.service = MediaQueryService(self.access, self.reader)

    async def query(self):
        return await self.service.list_for_reservation(ADMIN, TODAY)

    async def test_empty_reservation_has_two_empty_groups(self):
        result = await self.query()
        self.assertEqual(
            result.model_dump(mode="json"),
            {
                "reservation_id": str(TODAY),
                "groups": [
                    {"stage": "HANDOVER", "items": []},
                    {"stage": "GARAGE", "items": []},
                ],
            },
        )
        self.access.authorized_company.assert_awaited_once_with(
            actor_id=ADMIN, reservation_id=TODAY
        )
        self.reader.list_for_reservation.assert_awaited_once_with(
            company_id=COMPANY, reservation_id=TODAY
        )

    async def test_denied_or_missing_reservation_never_reads_media(self):
        self.access.authorized_company.return_value = None
        with self.assertRaises(ReservationUnavailable):
            await self.query()
        self.reader.list_for_reservation.assert_not_awaited()

    async def test_access_lookup_error_never_grants_access(self):
        self.access.authorized_company.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            await self.query()
        self.reader.list_for_reservation.assert_not_awaited()

    async def test_revoked_access_is_checked_again_on_refresh(self):
        await self.query()
        self.access.authorized_company.return_value = None
        with self.assertRaises(ReservationUnavailable):
            await self.query()
        self.reader.list_for_reservation.assert_awaited_once()

    async def test_mixed_scope_reader_result_fails_closed(self):
        for field in ("company_id", "reservation_id"):
            with self.subTest(field=field):
                self.reader.list_for_reservation.return_value = [
                    record(10),
                    record(11, **{field: UUID(int=99)}),
                ]
                with self.assertRaises(MediaScopeViolationError) as caught:
                    await self.query()
                self.assertNotIsInstance(caught.exception, ReservationUnavailable)
                self.assertNotIn(str(UUID(int=99)), str(caught.exception))

    async def test_rejects_out_of_scope_records_even_when_trashed(self):
        self.reader.list_for_reservation.return_value = [
            record(11, state="TRASHED", reservation_id=PREVIOUS)
        ]
        with self.assertRaises(MediaScopeViolationError):
            await self.query()

    async def test_rejects_duplicate_ids_even_across_groups_or_states(self):
        for duplicate in (
            record(11),
            record(11, stage="HANDOVER"),
            record(11, state="TRASHED"),
        ):
            with self.subTest(duplicate=duplicate):
                self.reader.list_for_reservation.return_value = [record(11), duplicate]
                with self.assertRaises(DuplicateMediaIdError):
                    await self.query()

    async def test_same_target_in_different_photos_is_allowed(self):
        self.reader.list_for_reservation.return_value = [
            record(11, covers=["FRONT"]),
            record(12, covers=["FRONT"]),
        ]
        self.assertEqual(len((await self.query()).groups[1].items), 2)

    async def test_result_is_immutable_and_serializes_as_arrays(self):
        self.reader.list_for_reservation.return_value = [record(11)]
        result = await self.query()
        group = result.groups[1]
        self.assertIsInstance(result.groups, tuple)
        self.assertIsInstance(group.items, tuple)
        for model, field in (
            (result, "reservation_id"),
            (group, "stage"),
            (group.items[0], "kind"),
        ):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                setattr(model, field, None)
        data = result.model_dump(mode="json")
        self.assertIsInstance(data["groups"], list)
        self.assertIsInstance(data["groups"][1]["items"], list)

    async def test_sorted_by_server_instant_then_id_not_capture_time(self):
        self.reader.list_for_reservation.return_value = [
            record(13, captured_at="2026-12-23T02:00:00Z"),
            record(12),
            record(15, received_at="2026-12-24T02:19:59Z"),
        ]
        items = (await self.query()).groups[1].items
        self.assertEqual([i.media_id.int for i in items], [15, 12, 13])

    async def test_only_active_records_appear_in_the_normal_list(self):
        self.reader.list_for_reservation.return_value = [
            record(11, state="TRASHED"),
            record(12, state="PURGED"),
            record(13, state="ARCHIVED"),
            record(14),
        ]
        items = (await self.query()).groups[1].items
        self.assertEqual([i.media_id.int for i in items], [14])

    async def test_preview_failure_does_not_hide_the_original_or_expose_internal_fields(
        self,
    ):
        self.reader.list_for_reservation.return_value = [
            record(11, preview_state="FAILED"),
            record(12, preview_state="PROCESSING"),
        ]
        data = (await self.query()).model_dump(mode="json")
        items = data["groups"][1]["items"]
        self.assertEqual([i["preview_state"] for i in items], ["FAILED", "PROCESSING"])
        self.assertEqual(
            items[0],
            {
                "media_id": str(UUID(int=11)),
                "kind": "IMAGE",
                "covers": [],
                "captured_at": None,
                "received_at": "2026-12-24T11:20:00+09:00",
                "preview_state": "FAILED",
            },
        )

    async def test_storage_failure_is_not_an_empty_reservation(self):
        self.reader.list_for_reservation.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            await self.query()


class ExampleTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.service = MediaQueryService(ExampleAccess(), ExampleReader())

    async def test_same_vehicle_on_two_bookings(self):
        today = await self.service.list_for_reservation(ADMIN, TODAY)
        previous = await self.service.list_for_reservation(ADMIN, PREVIOUS)
        self.assertEqual(
            [i.media_id.int for i in today.groups[1].items], [11, 12, 13, 14]
        )
        self.assertEqual(previous.groups[0].items, ())
        self.assertEqual([i.media_id.int for i in previous.groups[1].items], [16])

    async def test_video_and_four_photos_cover_five_targets(self):
        result = await self.service.list_for_reservation(ADMIN, TODAY)
        handover, garage = result.groups
        self.assertEqual([i.kind for i in handover.items], ["VIDEO"])
        self.assertEqual(len(garage.items), 4)
        self.assertEqual(garage.items[0].covers, ("FRONT", "LEFT"))
        self.assertEqual(len({c for i in garage.items for c in i.covers}), 5)

    async def test_no_files_is_different_from_other_company(self):
        empty = await self.service.list_for_reservation(ADMIN, EMPTY)
        self.assertEqual([g.items for g in empty.groups], [(), ()])
        with self.assertRaises(ReservationUnavailable):
            await self.service.list_for_reservation(ADMIN, OTHER_BOOKING)

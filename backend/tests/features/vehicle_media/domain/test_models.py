from unittest import TestCase
from uuid import UUID

from pydantic import ValidationError

from features.vehicle_media.domain.models import MediaRecord


class MediaRecordTests(TestCase):
    def setUp(self):
        self.fields = {
            "company_id": UUID(int=1),
            "reservation_id": UUID(int=2),
            "media_id": UUID(int=3),
            "stage": "GARAGE",
            "kind": "IMAGE",
            "state": "ACTIVE",
            "received_at": "2026-12-24T11:20:00+09:00",
            "preview_state": "PROCESSING",
        }

    def test_unknown_capture_time_and_unclassified_photo_are_allowed(self):
        photo = MediaRecord.model_validate(self.fields)
        self.assertIsNone(photo.captured_at)
        self.assertEqual(photo.covers, ())

    def test_rejects_timestamps_without_timezone(self):
        for field in ("captured_at", "received_at"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                MediaRecord.model_validate(self.fields | {field: "2026-12-24T11:20:00"})

    def test_rejects_unknown_values_instead_of_dropping_bad_rows(self):
        for field in ("stage", "kind", "state", "preview_state"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                MediaRecord.model_validate(self.fields | {field: "INVALID"})

    def test_rejects_duplicate_targets_in_one_photo(self):
        with self.assertRaises(ValidationError) as caught:
            MediaRecord.model_validate(self.fields | {"covers": ["FRONT", "FRONT"]})
        self.assertEqual(caught.exception.errors()[0]["loc"], ("covers",))

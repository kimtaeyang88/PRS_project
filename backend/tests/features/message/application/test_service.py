# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""합성 입력부터 최종 고객 문구까지 공개 호출 경로로 검사합니다."""

import os
from contextlib import asynccontextmanager
from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch as env_patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from features.message.presentation.dependencies import provide_message_service
from wiring import create_message_service, wire_message


def confirmation():
    return {
        "event_type": "RESERVATION_CONFIRMED",
        "event_id": "DEMO-B",
        "reservation_id": "10000000-0000-4000-8000-000000000001",
        "reservation_code": "P261222-AA-0001",
        "company_code": "AA",
        "reservation_version": 2,
        "recipient_id": "TEST-001",
        "saved": True,
        "payment_confirmed": True,
        "variables": {
            "intake_at": "2026-12-27T09:30:00+09:00",
            "release_at": "2026-12-30T18:40:00+09:00",
            "customer_name": "테스트고객",
            "handoff_location": "가상 인계 장소",
        },
    }


class ConfirmationServiceTest(TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(
            env_patch.dict(
                os.environ,
                PYTHON_DOTENV_DISABLED="1",
                MESSAGE_LANGFUSE_ENABLED="false",
                MESSAGE_AUDIT_PATH=f"{tmp}/audit.jsonl",
            )
        )
        self.names = {"AA": "차부탁해 실습", "AB": "주차대행 예시 B"}
        self.service = create_message_service(company_names=self.names)
        self.event = confirmation()

    def test_exact_customer_message(self):
        result = self.service.generate_confirmation(self.event)
        self.assertEqual(result["template_code"], "CHA-02")
        self.assertEqual(result["recipient_id"], "TEST-001")
        self.assertEqual(result["title"], "[차부탁해 실습] 예약 최종 확정 안내")
        self.assertEqual(
            result["body"],
            """입금이 확인되어 예약이 최종 확정되었습니다.

예약번호: P261222-AA-0001
차량 맡기는 시각: 2026-12-27 09:30 (한국 시간)
차량 찾는 시각: 2026-12-30 18:40 (한국 시간)

차량은 기본적으로 기사님과 직접 만나 맡기고 찾습니다.
차량을 맡기실 때는 공항 도착 30분 전에, 차량을 찾으실 때는 수하물을 수령한 후 연락해 주세요.

비대면으로 차량을 맡기거나 찾게 되는 경우, 기사님이 연락드려 이용 절차를 별도로 안내해 드립니다.

주차접수증이 필요하시면 홈페이지에서 발급받으실 수 있습니다.""",
        )

    def test_optional_time_line_disappears_without_changing_other_text(self):
        body = self.service.generate_confirmation(self.event)["body"]
        expected = body.replace("차량 찾는 시각: 2026-12-30 18:40 (한국 시간)\n", "")
        self.event["variables"].pop("release_at")
        self.assertEqual(
            self.service.generate_confirmation(self.event)["body"], expected
        )
        self.event["variables"]["release_at"] = None
        self.assertEqual(
            self.service.generate_confirmation(self.event)["body"], expected
        )

    def test_same_minute_times_display_equally_but_validate_seconds(self):
        times = self.event["variables"]
        times["intake_at"] = "2026-12-27T09:30:01+09:00"
        times["release_at"] = "2026-12-27T09:30:59+09:00"

        body = self.service.generate_confirmation(self.event)["body"]
        self.assertIn("차량 맡기는 시각: 2026-12-27 09:30 (한국 시간)", body)
        self.assertIn("차량 찾는 시각: 2026-12-27 09:30 (한국 시간)", body)

        for release_at in (times["intake_at"], "2026-12-27T09:30:00+09:00"):
            with (
                self.subTest(release_at=release_at),
                self.assertRaises(ValidationError),
            ):
                times["release_at"] = release_at
                self.service.generate_confirmation(self.event)

    def test_times_display_minute_without_rounding_across_midnight(self):
        self.event["variables"].update(
            intake_at="2026-12-27T23:59:59+09:00",
            release_at="2026-12-28T00:00:00+09:00",
        )
        body = self.service.generate_confirmation(self.event)["body"]
        self.assertIn("차량 맡기는 시각: 2026-12-27 23:59 (한국 시간)", body)
        self.assertIn("차량 찾는 시각: 2026-12-28 00:00 (한국 시간)", body)

    def test_requires_both_confirmations_as_booleans(self):
        for field in ("payment_confirmed", "saved"):
            for value in (False, "true", 1, None):
                with (
                    self.subTest(field=field, value=value),
                    self.assertRaises(ValidationError),
                ):
                    self.service.generate_confirmation(self.event | {field: value})
            with self.subTest(missing=field), self.assertRaises(ValidationError):
                self.service.generate_confirmation(
                    {k: v for k, v in self.event.items() if k != field}
                )

    def test_reject_wrong_event_invalid_identity_and_injected_fields(self):
        for patch in (
            {"event_type": "ACCOUNT_NOTICE_REQUESTED"},
            {"event_id": ""},
            {"reservation_id": "wrong-uuid"},
            {"reservation_version": 0},
            {"company_name": "임의 업체"},
            {"body": "임의 본문"},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                self.service.generate_confirmation(self.event | patch)

    def test_keeps_recipient_id_without_requiring_test_prefix(self):
        for recipient_id in (
            "REAL-001",
            "1ac8d6a3-18e7-4de7-9fe6-ed08a27b8cdb",
            "TEST-001",
        ):
            with self.subTest(recipient_id=recipient_id):
                result = self.service.generate_confirmation(
                    self.event | {"recipient_id": recipient_id}
                )
                self.assertEqual(result["recipient_id"], recipient_id)
                self.assertNotIn(recipient_id, result["body"])

    def test_rejects_invalid_recipient_id(self):
        for recipient_id in ("", "  ", "a b", "a\nb", "a/b", "x" * 97, 123, None):
            with (
                self.subTest(recipient_id=recipient_id),
                self.assertRaises(ValidationError) as exc,
            ):
                self.service.generate_confirmation(
                    self.event | {"recipient_id": recipient_id}
                )
            self.assertEqual(exc.exception.errors()[0]["loc"], ("recipient_id",))

    def test_reject_missing_or_invalid_times(self):
        for fields in (
            {},
            {"intake_at": "2026-02-29T09:30:00+09:00"},
            {"intake_at": "2026-12-27T09:30:00Z"},
            {"intake_at": "2026-12-27T25:00:00+09:00"},
            {
                "intake_at": "2026-12-27T09:30:00+09:00",
                "release_at": "2026-12-27T09:30:00+09:00",
            },
            {
                "intake_at": "2026-12-27T09:30:00+09:00",
                "release_at": "2026-12-27T08:30:00+09:00",
            },
        ):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.service.generate_confirmation(self.event | {"variables": fields})

    def test_company_comes_only_from_event(self):
        # 예약번호 형식에 의존하지 않고 같은 표시값에도 지정된 업체 설정을 사용합니다.
        event = self.event | {"reservation_code": "BOOKING-42"}
        for code, name in self.names.items():
            with self.subTest(code=code):
                result = self.service.generate_confirmation(
                    event | {"company_code": code}
                )
                self.assertEqual(result["title"], f"[{name}] 예약 최종 확정 안내")
                self.assertIn("예약번호: BOOKING-42", result["body"])

    def test_no_company_fallback_from_reservation_code(self):
        del self.event["company_code"]
        with self.assertRaises(ValidationError) as exc:
            self.service.generate_confirmation(self.event)
        self.assertEqual(exc.exception.errors()[0]["loc"], ("company_code",))

    def test_invalid_company_code(self):
        for code in ("", "aa", "A", "AAA", "A1", 12, None):
            with self.subTest(code=code), self.assertRaises(ValidationError):
                self.service.generate_confirmation(self.event | {"company_code": code})

    def test_unknown_company_has_no_fallback(self):
        self.event["company_code"] = "ZZ"
        with self.assertRaisesRegex(ValueError, "업체 설정"):
            self.service.generate_confirmation(self.event)

    def test_reservation_code_required_for_display(self):
        for code in ("", "   ", None, 123, "A\nB", "{서비스명}"):
            with self.subTest(code=code), self.assertRaises(ValidationError):
                self.service.generate_confirmation(
                    self.event | {"reservation_code": code}
                )
        del self.event["reservation_code"]
        with self.assertRaises(ValidationError):
            self.service.generate_confirmation(self.event)

    def test_company_settings_reject_invalid_code(self):
        with self.assertRaises(ValidationError):
            create_message_service(company_names={"123": "테스트"})

    def test_invalid_company_configuration(self):
        for name in ("   ", "{예약번호}", "가상\n업체"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                create_message_service(company_names={"AA": name})

    def test_no_input_mutation_or_internal_identifiers_in_customer_text(self):
        before = deepcopy(self.event)
        result = self.service.generate_confirmation(self.event)
        self.assertEqual(result, self.service.generate_confirmation(self.event))
        self.assertEqual(self.event, before)
        for private in (
            self.event["reservation_id"],
            self.event["event_id"],
            "테스트고객",
            "가상 인계 장소",
        ):
            self.assertNotIn(private, result["title"] + result["body"])

    def test_wiring_reuses_service_within_one_app(self):
        app = FastAPI()
        wire_message(app, company_names=self.names)
        resolve = app.dependency_overrides[provide_message_service]
        self.assertIs(resolve(), resolve())
        self.assertEqual(
            resolve().generate_confirmation(self.event),
            self.service.generate_confirmation(self.event),
        )

    def test_fastapi_shutdown_flushes_after_existing_lifespan(self):
        events = []

        @asynccontextmanager
        async def lifespan(app):
            events.append("startup")
            yield
            events.append("shutdown")

        app = FastAPI(lifespan=lifespan)
        wire_message(app, company_names=self.names)
        service = app.dependency_overrides[provide_message_service]()
        with env_patch.object(
            service, "flush_audit", side_effect=lambda: events.append("flush")
        ) as flush:
            with TestClient(app):
                service.generate_confirmation(self.event)
                self.assertEqual(events, ["startup"])
                flush.assert_not_called()
            flush.assert_called_once_with()

        self.assertEqual(events, ["startup", "shutdown", "flush"])

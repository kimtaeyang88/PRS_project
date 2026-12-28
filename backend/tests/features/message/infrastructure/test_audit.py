# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
"""합성 이벤트만 사용합니다. 팀 서버 설정이 있어도 외부 요청을 보내지 않습니다."""

import gzip
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from pydantic import ValidationError

from features.message.domain.templates import ConfirmationTemplate
from tests.features.message.application.test_service import confirmation
from wiring import create_message_service


class AuditTest(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "audit.jsonl"
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "MESSAGE_AUDIT_PATH": str(self.path),
                    "MESSAGE_LANGFUSE_ENABLED": "false",
                },
                clear=True,
            )
        )
        self.names = {"AA": "가상회사"}
        self.service = create_message_service(company_names=self.names)
        self.event = confirmation()

    def records(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def test_same_run_separate_attempts(self):
        run_id = uuid4()
        for _ in range(2):
            self.service.generate_confirmation(self.event, run_id=run_id)
        items = self.records()
        self.assertEqual([i["outcome"] for i in items], ["started", "generated"] * 2)
        self.assertEqual({i["run_id"] for i in items}, {run_id.hex})
        self.assertEqual(items[0]["attempt_id"], items[1]["attempt_id"])
        self.assertEqual(items[2]["attempt_id"], items[3]["attempt_id"])
        self.assertNotEqual(items[0]["attempt_id"], items[2]["attempt_id"])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        for item in items:
            self.assertEqual(
                set(item),
                {
                    "run_id",
                    "attempt_id",
                    "occurred_at",
                    "action",
                    "template_code",
                    "outcome",
                },
            )
            self.assertEqual(
                datetime.fromisoformat(item["occurred_at"]).utcoffset(), timedelta(0)
            )
            self.assertEqual(item["template_code"], "CHA-02")

    def test_rejections_and_template_error_preserve_exceptions(self):
        with self.assertRaises(ValidationError):
            self.service.generate_confirmation(
                self.event | {"recipient_id": "secret-value/invalid"}
            )
        with self.assertRaisesRegex(ValueError, "업체 설정"):
            self.service.generate_confirmation(self.event | {"company_code": "ZZ"})
        with (
            patch.object(
                ConfirmationTemplate, "render", side_effect=RuntimeError("secret-value")
            ),
            self.assertRaisesRegex(RuntimeError, "secret-value"),
        ):
            self.service.generate_confirmation(self.event)
        self.assertEqual(
            [i["outcome"] for i in self.records()],
            [
                "started",
                "invalid_input",
                "started",
                "unknown_company",
                "started",
                "render_failed",
            ],
        )
        self.assert_private(self.path.read_text())

    def assert_private(self, data):
        for value in (
            "secret-value",
            "테스트고객",
            "가상회사",
            "가상 인계 장소",
            "예약 최종 확정",
            "P261222-AA-0001",
            "TEST-001",
            "DEMO-B",
            self.event["reservation_id"],
            self.event["variables"]["intake_at"],
        ):
            self.assertNotIn(value, data)

    def test_writes_to_new_file_after_external_rotation(self):
        self.service.generate_confirmation(self.event)
        archived = self.path.with_suffix(".jsonl.1")
        original = self.path.read_bytes()
        self.path.rename(archived)

        self.service.generate_confirmation(self.event)
        self.assertEqual(archived.read_bytes(), original)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            [row["outcome"] for row in self.records()], ["started", "generated"]
        )

    def test_reject_unsafe_run_id(self):
        for value in (UUID(int=0), "secret-value"):
            with self.assertRaises(ValueError):
                self.service.generate_confirmation(self.event, run_id=value)
        self.assertFalse(self.path.exists())

    def test_parallel_calls_keep_records_separate(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(self.service.generate_confirmation, [self.event] * 100))
        grouped = {}
        for entry in self.records():
            grouped.setdefault(entry["run_id"], []).append(entry["outcome"])
        self.assertEqual(len(grouped), 100)
        self.assertTrue(
            all(pair == ["started", "generated"] for pair in grouped.values())
        )

    def test_local_failure_does_not_change_business_result(self):
        self.path.mkdir()
        with self.assertLogs("features.message", level="WARNING") as log:
            result = self.service.generate_confirmation(self.event)
        self.assertEqual(result["template_code"], "CHA-02")
        self.assertIn("write_failed", log.output[0])
        self.assert_private(str(log.output))

    def test_missing_config_does_not_default_to_cloud(self):
        os.environ["MESSAGE_LANGFUSE_ENABLED"] = "true"
        os.environ["LANGFUSE_SECRET_KEY"] = "secret-value"
        with self.assertLogs("wiring.message", level="WARNING") as log:
            create_message_service(company_names=self.names).generate_confirmation(
                self.event
            )
        self.assert_private(str(log.output))
        self.assertEqual(self.records()[-1]["outcome"], "generated")

    def test_insecure_endpoint_stays_local(self):
        os.environ.update(
            MESSAGE_LANGFUSE_ENABLED="true",
            LANGFUSE_BASE_URL="http://audit.invalid",
            LANGFUSE_PUBLIC_KEY="pk-lf-local",
            LANGFUSE_SECRET_KEY="secret-value",
        )
        with self.assertLogs("wiring.message", level="WARNING") as log:
            create_message_service(company_names=self.names).generate_confirmation(
                self.event
            )
        self.assert_private(str(log.output))
        self.assertEqual(self.records()[-1]["outcome"], "generated")

    def test_remote_failure_keeps_local_evidence(self):
        os.environ["MESSAGE_LANGFUSE_ENABLED"] = "true"
        with patch("wiring.message.LangfuseAudit") as adapter:
            adapter.return_value.write.side_effect = RuntimeError("secret-value")
            with self.assertLogs("features.message", level="WARNING") as log:
                service = create_message_service(company_names=self.names)
                service.generate_confirmation(self.event)
                with self.assertRaises(ValidationError):
                    service.generate_confirmation({})
        self.assert_private(str(log.output))
        self.assertEqual(
            [i["outcome"] for i in self.records()],
            ["started", "generated", "started", "invalid_input"],
        )

    def test_real_sdk_trace_id_and_safe_otlp_body(self):
        from langfuse import propagate_attributes
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
            ExportTraceServiceRequest,
        )
        from requests import Response

        os.environ.update(
            MESSAGE_LANGFUSE_ENABLED="true",
            LANGFUSE_BASE_URL="https://audit.invalid",
            LANGFUSE_PUBLIC_KEY=f"pk-lf-{uuid4()}",
            LANGFUSE_SECRET_KEY="secret-value",
        )
        run_id = uuid4()
        response = Response()
        response.status_code = 200
        response._content = b""
        # SDK 직렬화까지 실행하고 네트워크 전송 직전 요청을 검사합니다.
        with (
            patch("requests.Session.send", return_value=response) as send,
            propagate_attributes(user_id="private-user", session_id="private-session"),
        ):
            service = create_message_service(company_names=self.names)
            recipient_id = "1ac8d6a3-18e7-4de7-9fe6-ed08a27b8cdb"
            result = service.generate_confirmation(
                self.event | {"recipient_id": recipient_id}, run_id=run_id
            )
            self.assertEqual(result["recipient_id"], recipient_id)
            self.assertNotIn("대표번호:", result["body"])
            with self.assertRaises(ValidationError):
                service.generate_confirmation(
                    {"secret-value": "테스트고객"}, run_id=run_id
                )
            service.flush_audit()
        spans = []
        for call in send.call_args_list:
            request = call.args[0]
            self.assertEqual(
                request.url, "https://audit.invalid/api/public/otel/v1/traces"
            )
            body = request.body
            if request.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            self.assert_private(body.decode(errors="replace"))
            self.assertNotIn(recipient_id.encode(), body)
            self.assertNotIn(b"private-user", body)
            self.assertNotIn(b"private-session", body)
            batch = ExportTraceServiceRequest.FromString(body)
            for resource in batch.resource_spans:
                for scope in resource.scope_spans:
                    spans.extend(scope.spans)
        self.assertEqual(len(spans), 4)
        for span, item in zip(spans, self.records(), strict=True):
            self.assertEqual(span.trace_id.hex(), run_id.hex)
            self.assertEqual(
                span.name, f"message.confirmation.generate.{item['outcome']}"
            )
            self.assertIn(item["attempt_id"], str(span.attributes))

# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
from unittest import TestCase

from pydantic import ValidationError

from features.message.domain.templates import ConfirmationTemplate


class TemplateTest(TestCase):
    def test_reject_malformed_templates(self):
        fields = {
            "code": "CHA-02",
            "event_type": "RESERVATION_CONFIRMED",
            "heading": "[{서비스명}] 예약 확정",
            "body": "{예약번호}\n입고: {차량맡기는시각}",
            "optional_after": "입고: {차량맡기는시각}",
            "optional_lines": ["출차: {차량찾는시각}"],
        }
        ConfirmationTemplate.model_validate(fields)
        for patch in (
            {"code": "CHA-01"},
            {"heading": "예약 확정"},
            {"body": "입고: {차량맡기는시각}"},
            {"body": fields["body"] + " {미등록}"},
            {"body": fields["body"] + " {"},
            {"optional_after": "없는 줄"},
            {"optional_lines": ["출차: {예약번호}"]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                ConfirmationTemplate.model_validate(fields | patch)

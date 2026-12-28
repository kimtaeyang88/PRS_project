# Copyright © 2026 axfehlerlee (이정은). All rights reserved.
from unittest import TestCase
from uuid import uuid4

from pydantic import TypeAdapter

from features.message.domain.models import ReservationID


class MessageInputTest(TestCase):
    def test_uuid_normalized(self):
        uid = uuid4()
        self.assertEqual(
            TypeAdapter(ReservationID).validate_python(uid.hex.upper()), str(uid)
        )

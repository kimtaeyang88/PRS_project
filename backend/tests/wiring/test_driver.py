import asyncio
import json
import os
import tempfile
from datetime import date
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from features.driver.application.dispatch import (
    DispatchRequest,
    DispatchStage,
    DispatchTrigger,
)
from wiring.driver import _langfuse_callbacks, create_dispatch_engine, mask_private

D = "2026-12-30"


def write_folder(folder: Path) -> None:
    """D1 한 명, 09:00 입고 A 한 건짜리 JSON 폴더"""
    window = {"start": f"{D}T05:00:00+09:00", "end": f"{D}T19:00:00+09:00"}
    tables = {
        "drivers.json": [{"id": "D1", "company_id": "AA", "name": "이름", "phone": ""}],
        "driver_availability.json": [
            {
                "driver_id": "D1",
                "company_id": "AA",
                "work_date": D,
                "available": True,
                "shift": "ALL_DAY",
                "work_windows": [window],
            }
        ],
        "driver_jobs.json": [
            {
                "reservation_id": "A",
                "company_id": "AA",
                "work_date": D,
                "leg": "INTAKE",
                "terminal": "T1",
                "scheduled_at": f"{D}T09:00:00+09:00",
                "handover": "FACE_TO_FACE",
            }
        ],
    }
    for name, rows in tables.items():
        (folder / name).write_text(json.dumps(rows), encoding="utf-8")


class DriverWiringTest(TestCase):
    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in ("LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
            os.environ.pop(key, None)
        # 저장소 루트의 .env를 읽어 실제 키가 켜지지 않게 한다.
        loader = patch("wiring.driver.load_environment")
        loader.start()
        self.addCleanup(loader.stop)

    def test_JSON_폴더로_조립한_엔진이_당일_흐름을_끝까지_돌린다(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_folder(Path(tmp))
            engine = create_dispatch_engine(data_dir=Path(tmp))
            request = DispatchRequest(
                "run-1",
                "AA",
                date(2026, 12, 30),
                DispatchTrigger.SAME_DAY,
            )
            done = asyncio.run(engine.run(request))
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertEqual(done.errors, ())
        self.assertEqual(
            [r.assignment.driver_id for r in done.plan.recommendations], ["D1"]
        )

    def test_JSON_폴더_흐름은_규칙에_맞지_않는_가맹점_코드를_입력_오류로_멈춘다(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_folder(Path(tmp))
            engine = create_dispatch_engine(data_dir=Path(tmp))
            for company_id in ("aa", "ABC", "A1"):
                with self.subTest(company_id=company_id):
                    request = DispatchRequest(
                        f"run-{company_id}",
                        company_id,
                        date(2026, 12, 30),
                        DispatchTrigger.SAME_DAY,
                    )
                    stopped = asyncio.run(engine.run(request))
                    self.assertIs(stopped.stage, DispatchStage.REVIEW_INPUT)
                    self.assertEqual(
                        [(e.code.value, e.ref) for e in stopped.errors],
                        [("INVALID_REQUEST", "company_id")],
                    )

    def test_JSON_폴더의_가맹점_코드가_규칙에_맞지_않으면_엔진을_만들_때_거부한다(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_folder(Path(tmp))
            path = Path(tmp) / "drivers.json"
            rows = json.loads(path.read_text(encoding="utf-8"))
            rows[0]["company_id"] = "co1"
            path.write_text(json.dumps(rows), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "drivers.json.*company_id"):
                create_dispatch_engine(data_dir=Path(tmp))

    def test_키가_없으면_실행_기록_콜백이_없다(self):
        self.assertEqual(_langfuse_callbacks(), ())

    def test_주소가_잘못이면_기록_없이_돌리고_키를_로그에_남기지_않는다(self):
        secret = str(uuid4())
        os.environ.update(
            LANGFUSE_BASE_URL="http://langfuse.invalid",
            LANGFUSE_PUBLIC_KEY=f"pk-lf-{uuid4()}",
            LANGFUSE_SECRET_KEY=secret,
        )
        with self.assertLogs("wiring.driver", level="WARNING") as log:
            self.assertEqual(_langfuse_callbacks(), ())
        self.assertNotIn(secret, str(log.output))

    def test_키와_주소가_있으면_run_id마다_콜백을_만든다(self):
        os.environ.update(
            LANGFUSE_BASE_URL="https://langfuse.invalid",
            LANGFUSE_PUBLIC_KEY=f"pk-lf-{uuid4()}",
            LANGFUSE_SECRET_KEY=str(uuid4()),
        )
        callbacks = _langfuse_callbacks()
        self.assertTrue(callable(callbacks))
        first, second = callbacks("run-1"), callbacks("run-1")
        self.assertEqual(len(first), 1)
        self.assertIsNot(first[0], second[0])  # 실행마다 새 콜백


class MaskTest(TestCase):
    def test_개인_정보_항목의_값만_가린다(self):
        data = {
            "jobs": [{"reservation_id": "R1", "leg": "INTAKE", "scheduled_at": "x"}],
            "driver": {"driver_id": "D1", "name": "이름", "phone": "010", "memo": "m"},
            "count": 3,
        }
        masked = mask_private(data=data)
        self.assertEqual(masked["jobs"][0]["reservation_id"], "[masked]")
        self.assertEqual(masked["jobs"][0]["leg"], "INTAKE")
        self.assertEqual(
            masked["driver"],
            {
                "driver_id": "D1",
                "name": "[masked]",
                "phone": "[masked]",
                "memo": "[masked]",
            },
        )
        self.assertEqual(masked["count"], 3)
        # 원본은 바뀌지 않는다.
        self.assertEqual(data["driver"]["name"], "이름")

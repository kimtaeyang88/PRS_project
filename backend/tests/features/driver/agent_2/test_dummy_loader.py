import json
import tempfile
from pathlib import Path
from unittest import TestCase

from features.driver.agent_2.domain.entities import (
    BusyInterval,
    ConfirmedAssignment,
    Handover,
    JobKey,
    Leg,
    Shift,
    Terminal,
)

from .dummy_loader import load_scenario

JOBS = [
    {
        "reservation_id": "R1",
        "leg": "INTAKE",
        "terminal": "T1",
        "scheduled_at": "2026-12-28T09:00:00+09:00",
    },
    {
        "reservation_id": "R2",
        "leg": "INTAKE",
        "terminal": "T2",
        "scheduled_at": "2026-12-28T10:00:00+09:00",
        "handover": "CONTACTLESS",
    },
]
AVAILABILITY = [
    {"driver_id": "D1", "available": True},
    {"driver_id": "D2", "available": False, "shift": "MORNING"},
]
ASSIGNMENTS = [
    {
        "driver_id": "D1",
        "terminal": "T1",
        "reservation_id": "OLD",
        "leg": "RELEASE",
        "start": "2026-12-28T07:00:00+09:00",
        "end": "2026-12-28T08:00:00+09:00",
    }
]


def write(folder, name, data):
    (Path(folder) / name).write_text(json.dumps(data), encoding="utf-8")


class DummyLoaderTest(TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        write(self.dir, "jobs.json", JOBS)
        write(self.dir, "availability.json", AVAILABILITY)

    def test_정상_로드(self):
        write(self.dir, "assignments.json", ASSIGNMENTS)
        write(self.dir, "excluded.json", ["D9"])
        write(self.dir, "expected.json", {"R1": ["D1"]})

        scenario = load_scenario(self.dir)

        self.assertEqual(scenario.jobs[0].handover, Handover.FACE_TO_FACE)
        self.assertEqual(scenario.jobs[1].handover, Handover.CONTACTLESS)
        self.assertEqual(scenario.jobs[1].terminal, Terminal.T2)
        self.assertEqual(scenario.availability[0].shift, Shift.ALL_DAY)
        self.assertEqual(scenario.availability[1].shift, Shift.MORNING)
        self.assertFalse(scenario.availability[1].available)
        interval = BusyInterval(
            JobKey("OLD", Leg.RELEASE),
            scenario.confirmed[0].interval.start,
            scenario.confirmed[0].interval.end,
        )
        self.assertEqual(
            scenario.confirmed, (ConfirmedAssignment("D1", Terminal.T1, interval),)
        )
        self.assertEqual(scenario.excluded_driver_ids, ("D9",))
        self.assertEqual(scenario.expected, {"R1": ["D1"]})

    def test_오프셋_없는_시각은_거부한다(self):
        bad = [{**JOBS[0], "scheduled_at": "2026-12-28T09:00:00"}]
        write(self.dir, "jobs.json", bad)
        with self.assertRaises(ValueError):
            load_scenario(self.dir)

    def test_배정의_오프셋_없는_시각도_거부한다(self):
        write(
            self.dir,
            "assignments.json",
            [{**ASSIGNMENTS[0], "end": "2026-12-28T08:00"}],
        )
        with self.assertRaises(ValueError):
            load_scenario(self.dir)

    def test_필수_파일이_없으면_실패한다(self):
        for name in ("jobs.json", "availability.json"):
            with self.subTest(name=name):
                (Path(self.dir) / name).unlink()
                with self.assertRaises(FileNotFoundError):
                    load_scenario(self.dir)
                write(self.dir, name, [])

    def test_선택_파일을_생략하면_비어_있다(self):
        scenario = load_scenario(self.dir)
        self.assertEqual(scenario.confirmed, ())
        self.assertEqual(scenario.excluded_driver_ids, ())
        self.assertIsNone(scenario.expected)

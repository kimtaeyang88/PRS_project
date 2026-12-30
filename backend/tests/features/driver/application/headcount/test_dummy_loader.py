import json
import tempfile
from datetime import date
from pathlib import Path
from unittest import TestCase

from features.driver.application.headcount.comparison import analyse
from features.driver.application.headcount.integration import team_scenario
from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Handover, Leg, Terminal

from .dummy_loader import DAY, appointment, load_scenario

JOBS = [
    {
        "reservation_id": "R1",
        "leg": "INTAKE",
        "terminal": "T1",
        "scheduled_at": "2026-12-30T09:00:00+09:00",
    }
]
AVAILABILITY = [{"driver_id": "D1", "available": True}]


def write(folder, name, data):
    (folder / name).write_text(json.dumps(data), encoding="utf-8")


class DummyLoaderTest(TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        write(self.folder, "jobs.json", JOBS)

    def test_정상_로드(self):
        write(self.folder, "availability.json", AVAILABILITY)
        case = load_scenario(self.folder, work_date=DAY)
        self.assertIs(case.jobs[0].leg, Leg.INTAKE)
        self.assertIs(case.jobs[0].terminal, Terminal.T1)
        self.assertIs(case.jobs[0].handover, Handover.FACE_TO_FACE)
        if case.drivers is None:
            self.fail("출근표가 누락됐습니다")
        self.assertEqual(case.drivers[0].shift, "FULL")
        self.assertEqual(case.jobs[0].minute, 540)

    def test_근무표_미입력과_출근자_0명을_구분한다(self):
        unknown = load_scenario(self.folder, work_date=DAY)
        write(self.folder, "availability.json", [])
        empty = load_scenario(self.folder, work_date=DAY)
        self.assertIsNone(unknown.drivers)
        self.assertEqual(empty.drivers, ())
        self.assertFalse(analyse(unknown)["roster"]["basic"]["known"])
        self.assertEqual(analyse(empty)["roster"]["basic"]["available"], 0)

    def test_업무일이_없으면_폴더를_읽지_않는다(self):
        with self.assertRaises(ValueError):
            load_scenario(self.folder)

    def test_예약_파일이_없으면_실패한다(self):
        with self.assertRaises(FileNotFoundError):
            load_scenario(self.folder / "missing", work_date=DAY)

    def test_오프셋_없는_시각은_거부한다(self):
        write(
            self.folder,
            "jobs.json",
            [{**JOBS[0], "scheduled_at": "2026-12-30T09:00:00"}],
        )
        with self.assertRaises(ValueError):
            load_scenario(self.folder, work_date=DAY)

    def test_파일과_공통_객체의_계산_결과가_같다(self):
        write(
            self.folder,
            "day.json",
            {
                "meta": {"id": "test_day"},
                "work_date": DAY.isoformat(),
                "jobs": [*JOBS, {**JOBS[0], "status": "CANCELLED", "memo": "공사"}],
                "driver_availability": [{**AVAILABILITY[0], "shift": "ALL_DAY"}],
            },
        )
        case = load_scenario(self.folder / "day.json")
        other = team_scenario(
            [appointment("R1", 9)],
            work_date=DAY,
            roster=[DriverAvailability("D1", True)],
        )
        self.assertEqual(case.cancelled, 1)
        self.assertEqual(case.memos, ())
        self.assertEqual(case.jobs, other.jobs)
        self.assertEqual(case.drivers, other.drivers)
        report = analyse(case)
        expected = analyse(other)
        self.assertEqual(report["forecast"], expected["forecast"])
        self.assertEqual(report["roster"], expected["roster"])
        with self.assertRaises(ValueError):
            load_scenario(self.folder / "day.json", work_date=date(2026, 12, 31))

from dataclasses import FrozenInstanceError, is_dataclass
from datetime import time
from unittest import TestCase

from features.driver.agent_2.domain import availability, entities
from features.driver.domain import assignment, driver, enums, job, rules

ORIGINS = {
    "Agent2Availability": availability,
    "DriverJob": job,
    "JobKey": job,
    "BusyInterval": job,
    "Driver": driver,
    "DriverAvailability": driver,
    "ConfirmedAssignment": driver,
    "Assignment": assignment,
    "Leg": enums,
    "Terminal": enums,
    "Handover": enums,
    "Shift": enums,
    "AssignmentStatus": enums,
    "PlanningRules": rules,
    "KST": rules,
}


class EntitiesTest(TestCase):
    def test_원본과_같은_객체를_내보낸다(self):
        for name, module in ORIGINS.items():
            with self.subTest(name=name):
                self.assertIs(getattr(entities, name), getattr(module, name))

    def test_all이_내보낸_이름과_일치한다(self):
        self.assertEqual(set(entities.__all__), set(ORIGINS))


class Agent2AvailabilityTest(TestCase):
    def test_공통_근무표를_확장한다(self):
        row = entities.Agent2Availability("D1", True)
        self.assertIsInstance(row, entities.DriverAvailability)
        self.assertEqual(row.shift, entities.Shift.ALL_DAY)

    def test_근무_시간_기본값은_없음이다(self):
        row = entities.Agent2Availability("D1", True)
        self.assertIsNone(row.work_start)
        self.assertIsNone(row.work_end)

    def test_근무_시간을_담는다(self):
        row = entities.Agent2Availability(
            "D1", True, entities.Shift.MORNING, time(5, 0), time(11, 0)
        )
        self.assertEqual((row.work_start, row.work_end), (time(5, 0), time(11, 0)))

    def test_값을_바꿀_수_없다(self):
        row = entities.Agent2Availability("D1", True)
        self.assertTrue(is_dataclass(row))
        with self.assertRaises(FrozenInstanceError):
            row.work_start = time(5, 0)  # type: ignore[misc]

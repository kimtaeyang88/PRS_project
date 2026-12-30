from dataclasses import FrozenInstanceError, is_dataclass
from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain import assignment, driver, enums, job, rules
from features.driver.domain.selection import availability, entities

ORIGINS = {
    "Agent2Availability": availability,
    "WorkWindow": availability,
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


KST = timezone(timedelta(hours=9))


def window(start_hour: int, end_hour: int) -> entities.WorkWindow:
    return entities.WorkWindow(
        datetime(2027, 1, 5, start_hour, tzinfo=KST),
        datetime(2027, 1, 5, end_hour, tzinfo=KST),
    )


class Agent2AvailabilityTest(TestCase):
    def test_공통_근무표를_확장한다(self):
        row = entities.Agent2Availability("D1", True)
        self.assertIsInstance(row, entities.DriverAvailability)
        self.assertEqual(row.shift, entities.Shift.ALL_DAY)

    def test_근무_구간_기본값은_빈_튜플이다(self):
        row = entities.Agent2Availability("D1", True)
        self.assertEqual(row.work_windows, ())

    def test_근무_구간을_담는다(self):
        row = entities.Agent2Availability(
            "D1", True, entities.Shift.MORNING, (window(5, 11),)
        )
        self.assertEqual(row.work_windows, (window(5, 11),))

    def test_값을_바꿀_수_없다(self):
        row = entities.Agent2Availability("D1", True)
        self.assertTrue(is_dataclass(row))
        with self.assertRaises(FrozenInstanceError):
            row.work_windows = (window(5, 11),)  # type: ignore[misc]

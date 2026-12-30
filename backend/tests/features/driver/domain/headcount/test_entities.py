from unittest import TestCase

from features.driver.domain import assignment, driver, enums, job, rules
from features.driver.domain.headcount import entities

ORIGINS = {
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

from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import ConfirmedAssignment, DriverAvailability
from features.driver.domain.enums import Leg, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.adjustment import InvalidPlan
from features.driver.domain.service.replacement import (
    find_all_replacements,
    replace_driver,
)
from features.driver.domain.service.schedule import possible_intervals

NINE = datetime(2026, 12, 28, 9, tzinfo=timezone(timedelta(hours=9)))
RULES = PlanningRules()
JOBS = [DriverJob(rid, Leg.INTAKE, Terminal.T1, NINE) for rid in ("A", "B")]
# D1은 A, D2는 같은 시각의 B를 맡았고 D3만 비어 있으며 D4는 휴무다.
DRIVERS = [
    DriverAvailability("D1", True),
    DriverAvailability("D2", True),
    DriverAvailability("D3", True),
    DriverAvailability("D4", False),
]


def assigned(job, driver_id):
    interval = possible_intervals(job, RULES)[0]
    detail = ConfirmedAssignment(driver_id, job.terminal, interval)
    return Assignment(f"ASG-{job.reservation_id}", detail, "M1")


class ReplacementTest(TestCase):
    def setUp(self):
        self.first, self.second = assigned(JOBS[0], "D1"), assigned(JOBS[1], "D2")
        self.saved = [self.first, self.second]

    def test_only_free_working_drivers_can_replace(self):
        self.assertEqual(
            find_all_replacements(JOBS, self.saved, DRIVERS, RULES),
            {"ASG-A": ("D3",), "ASG-B": ("D3",)},
        )

    def test_released_assignment_is_excluded(self):
        self.first.release()
        found = find_all_replacements(JOBS, self.saved, DRIVERS, RULES)
        # A에서 풀려난 D1은 B를 대신 맡을 수 있다.
        self.assertEqual(found, {"ASG-B": ("D1", "D3")})

    def test_cancelled_reservation_cannot_be_replaced(self):
        # A 예약이 취소되어 B만 남으면 A는 비어 있는 D3로도 바꿀 수 없다.
        jobs = [JOBS[1]]
        found = find_all_replacements(jobs, self.saved, DRIVERS, RULES)
        self.assertEqual(found["ASG-A"], ())
        with self.assertRaises(InvalidPlan):
            replace_driver(
                self.first, "D3", "NEW", "M2", jobs, self.saved, DRIVERS, RULES
            )
        self.assertTrue(self.first.is_active)

    def test_replacing_releases_the_old_assignment(self):
        new = replace_driver(
            self.first, "D3", "NEW", "M2", JOBS, self.saved, DRIVERS, RULES
        )
        self.assertFalse(self.first.is_active)
        self.assertEqual((new.assignment_id, new.detail.driver_id), ("NEW", "D3"))
        self.assertEqual(new.detail.interval, self.first.detail.interval)

    def test_each_assignment_keeps_its_own_manager(self):
        # M1이 승인한 배정을 M2가 바꾸면 새 배정에만 M2가 남는다.
        new = replace_driver(
            self.first, "D3", "NEW", "M2", JOBS, self.saved, DRIVERS, RULES
        )
        self.assertEqual((self.first.assigned_by, new.assigned_by), ("M1", "M2"))

    def test_unavailable_driver_changes_nothing(self):
        for driver_id in ("D2", "D4"):
            with self.subTest(driver_id), self.assertRaises(InvalidPlan):
                replace_driver(
                    self.first,
                    driver_id,
                    "NEW",
                    "M2",
                    JOBS,
                    self.saved,
                    DRIVERS,
                    RULES,
                )
        self.assertTrue(self.first.is_active)

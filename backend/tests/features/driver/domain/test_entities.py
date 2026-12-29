from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.assignment import Assignment, InvalidStatusChange
from features.driver.domain.driver import ConfirmedAssignment, Driver
from features.driver.domain.enums import AssignmentStatus, Leg, Terminal
from features.driver.domain.job import BusyInterval, JobKey

START = datetime(2026, 12, 28, 8, 35, tzinfo=timezone(timedelta(hours=9)))


def assignment(assignment_id="ASG-1", driver_id="D1"):
    interval = BusyInterval(
        JobKey("A", Leg.INTAKE), START, START + timedelta(minutes=50)
    )
    return Assignment(
        assignment_id, ConfirmedAssignment(driver_id, Terminal.T1, interval), "M1"
    )


class DriverTest(TestCase):
    def test_same_id_is_same_driver(self):
        self.assertEqual(Driver("D1", "김기사"), Driver("D1", "김민수"))
        self.assertNotEqual(Driver("D1", "김기사"), Driver("D2", "김기사"))


class AssignmentEntityTest(TestCase):
    def test_same_id_is_same_assignment_after_status_change(self):
        completed = assignment()
        completed.complete()
        self.assertEqual(completed, assignment())
        self.assertNotEqual(assignment("ASG-1"), assignment("ASG-2"))

    def test_pending_to_completed_to_released(self):
        target = assignment()
        self.assertIs(target.status, AssignmentStatus.PENDING)
        target.complete()
        self.assertIs(target.status, AssignmentStatus.COMPLETED)
        self.assertTrue(target.is_active)
        target.release()
        self.assertIs(target.status, AssignmentStatus.RELEASED)
        self.assertFalse(target.is_active)

    def test_pending_can_be_released(self):
        target = assignment()
        target.release()
        self.assertIs(target.status, AssignmentStatus.RELEASED)

    def test_completed_cannot_be_completed_again(self):
        target = assignment()
        target.complete()
        with self.assertRaises(InvalidStatusChange):
            target.complete()

    def test_released_cannot_change(self):
        target = assignment()
        target.release()
        for change in (target.complete, target.release):
            with (
                self.subTest(change=change.__name__),
                self.assertRaises(InvalidStatusChange),
            ):
                change()
        self.assertIs(target.status, AssignmentStatus.RELEASED)

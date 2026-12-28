from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import ConfirmedAssignment
from features.driver.domain.enums import Leg, Terminal
from features.driver.domain.job import BusyInterval, DriverJob
from features.driver.domain.service.remaining import find_remaining_work

NINE = datetime(2026, 12, 28, 9, tzinfo=timezone(timedelta(hours=9)))
INTAKE = DriverJob("A", Leg.INTAKE, Terminal.T1, NINE)
RELEASE = DriverJob("A", Leg.RELEASE, Terminal.T1, NINE + timedelta(hours=9))


def assigned(job):
    interval = BusyInterval(job.key, NINE, NINE + timedelta(minutes=50))
    detail = ConfirmedAssignment("D1", Terminal.T1, interval)
    return Assignment("ASG-1", detail, "M1")


class RemainingWorkTest(TestCase):
    def test_assigned_job_becomes_driver_schedule(self):
        assignment = assigned(INTAKE)
        # 같은 예약이라도 출고는 아직 남아 있다.
        for complete in (False, True):
            with self.subTest(complete=complete):
                if complete:
                    assignment.complete()
                work = find_remaining_work([INTAKE, RELEASE], [assignment])
                self.assertEqual(work.jobs, (RELEASE,))
                self.assertEqual(work.confirmed, (assignment.detail,))

    def test_released_job_remains(self):
        assignment = assigned(INTAKE)
        assignment.release()
        work = find_remaining_work([INTAKE, RELEASE], [assignment])
        self.assertEqual(work.jobs, (INTAKE, RELEASE))
        self.assertEqual(work.confirmed, ())

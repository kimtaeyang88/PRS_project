from datetime import UTC, datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.driver import ConfirmedAssignment, DriverAvailability
from features.driver.domain.enums import Handover, Leg, Shift, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.selection import select_candidates

KST = timezone(timedelta(hours=9))


def at(hour, minute=0):
    return datetime(2026, 12, 28, hour, minute, tzinfo=KST)


def intake(rid, when, terminal=Terminal.T1, handover=Handover.FACE_TO_FACE):
    return DriverJob(rid, Leg.INTAKE, terminal, when, handover)


def busy(driver_id, start, end, terminal=Terminal.T1):
    interval = BusyInterval(JobKey("OLD", Leg.INTAKE), start, end)
    return ConfirmedAssignment(driver_id, terminal, interval)


class SelectionTest(TestCase):
    def setUp(self):
        self.rules = PlanningRules()
        self.driver = DriverAvailability("D1", True)

    def ids(self, job, drivers, **kwargs):
        result = select_candidates([job], drivers, self.rules, **kwargs)
        return result.candidates[0].driver_ids

    def test_absent_and_excluded_drivers_are_removed(self):
        drivers = [
            self.driver,
            DriverAvailability("D2", False),
            DriverAvailability("D3", True),
        ]
        result = select_candidates(
            [intake("A", at(9))], drivers, self.rules, excluded_driver_ids={"D3"}
        )
        self.assertEqual(result.candidates[0].driver_ids, ("D1",))
        self.assertEqual(result.available_count, 1)

    def test_shift_uses_departure_time(self):
        drivers = [
            DriverAvailability("AM", True, Shift.MORNING),
            DriverAvailability("PM", True, Shift.AFTERNOON),
        ]
        # 12:20 약속은 11:55, 12:25 약속은 12:00에 출발한다.
        self.assertEqual(self.ids(intake("A", at(12, 20)), drivers), ("AM",))
        self.assertEqual(self.ids(intake("A", at(12, 25)), drivers), ("PM",))

    def test_shift_uses_korean_time(self):
        drivers = [
            DriverAvailability("AM", True, Shift.MORNING),
            DriverAvailability("PM", True, Shift.AFTERNOON),
        ]
        # 같은 시각을 UTC로 전달해도 한국 시간으로 오전 / 오후를 판단한다.
        for when, expected in ((at(9), ("AM",)), (at(15), ("PM",))):
            with self.subTest(when=when):
                job = intake("A", when.astimezone(UTC))
                self.assertEqual(self.ids(job, drivers), expected)

    def test_gap_after_confirmed_job(self):
        confirmed = [busy("D1", at(8), at(9))]
        # 9:35 약속은 9:10에 출발해 여유 10분을 채운다.
        for when, expected in ((at(9, 35), ("D1",)), (at(9, 30), ())):
            with self.subTest(when=when):
                job = intake("A", when)
                self.assertEqual(
                    self.ids(job, [self.driver], confirmed=confirmed), expected
                )

    def test_gap_before_confirmed_job(self):
        # 9:00 약속은 9:25에 복귀한다.
        job = intake("A", at(9))
        for start, expected in ((at(9, 35), ("D1",)), (at(9, 30), ())):
            with self.subTest(start=start):
                confirmed = [busy("D1", start, at(11))]
                self.assertEqual(
                    self.ids(job, [self.driver], confirmed=confirmed), expected
                )

    def test_terminal_change_needs_more_gap(self):
        confirmed = [busy("D1", at(8), at(9), Terminal.T2)]
        for when, expected in ((at(9, 45), ("D1",)), (at(9, 40), ())):
            with self.subTest(when=when):
                job = intake("A", when)
                self.assertEqual(
                    self.ids(job, [self.driver], confirmed=confirmed), expected
                )

    def test_contactless_intake_can_wait(self):
        job = intake("A", at(9), handover=Handover.CONTACTLESS)
        drivers = [self.driver, DriverAvailability("PM", True, Shift.AFTERNOON)]
        confirmed = [busy("D1", at(8), at(11))]
        self.assertEqual(self.ids(job, drivers, confirmed=confirmed), ("D1", "PM"))

    def test_jobs_without_driver_are_reported(self):
        jobs = [intake("A", at(9)), intake("B", at(15))]
        drivers = [DriverAvailability("AM", True, Shift.MORNING)]
        result = select_candidates(jobs, drivers, self.rules)
        self.assertEqual(result.unassignable_keys, (JobKey("B", Leg.INTAKE),))

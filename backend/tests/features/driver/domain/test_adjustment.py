from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import ConfirmedAssignment, DriverAvailability
from features.driver.domain.enums import AssignReason, Handover, Leg, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.absence import mark_absent, release_absent_driver
from features.driver.domain.service.adjustment import (
    DriverChoice,
    InvalidPlan,
    change_drivers,
    check_plan,
)
from features.driver.domain.service.assignment import recommend_assignments
from features.driver.domain.service.selection import select_candidates

KST = timezone(timedelta(hours=9))
A, B = JobKey("A", Leg.INTAKE), JobKey("B", Leg.INTAKE)


def at(hour, minute=0):
    return datetime(2026, 12, 28, hour, minute, tzinfo=KST)


def job(rid, when, handover=Handover.FACE_TO_FACE):
    return DriverJob(rid, Leg.INTAKE, Terminal.T1, when, handover)


class AdjustmentTest(TestCase):
    def setUp(self):
        self.rules = PlanningRules()
        self.drivers = [DriverAvailability("D1", True), DriverAvailability("D2", True)]

    def recommend(self, jobs):
        self.jobs = jobs
        self.candidates = select_candidates(jobs, self.drivers, self.rules).candidates
        return recommend_assignments(jobs, self.candidates, self.drivers, self.rules)

    def change(self, plan, *choices):
        return change_drivers(
            plan,
            choices,
            AssignReason.MANAGER_SELECTED,
            self.jobs,
            self.candidates,
            self.drivers,
            self.rules,
            (),
        )

    def picks(self, plan):
        return {
            r.assignment.interval.job_key: r.assignment.driver_id
            for r in plan.recommendations
        }

    def test_no_change_keeps_the_same_plan(self):
        plan = self.recommend(
            [job("A", at(9)), job("B", at(9), Handover.CONTACTLESS), job("C", at(10))]
        )
        self.assertEqual(self.change(plan), plan)

    def test_drivers_can_be_swapped_together(self):
        plan = self.recommend([job("A", at(9)), job("B", at(9))])
        changed = self.change(plan, DriverChoice(A, "D2"), DriverChoice(B, "D1"))
        self.assertEqual(self.picks(changed), {A: "D2", B: "D1"})
        self.assertIs(changed.recommendations[0].reason, AssignReason.MANAGER_SELECTED)

    def test_job_can_be_left_unassigned(self):
        plan = self.recommend([job("A", at(9))])
        self.assertEqual(self.change(plan, DriverChoice(A, None)).unassigned_keys, (A,))

    def test_invalid_changes_are_rejected(self):
        plan = self.recommend([job("A", at(9)), job("B", at(9))])
        cases = {
            "겹침": [DriverChoice(B, "D1")],
            "후보 아님": [DriverChoice(A, "D9")],
            "없는 작업": [DriverChoice(JobKey("Z", Leg.INTAKE), "D1")],
            "두 번 선택": [DriverChoice(A, "D1"), DriverChoice(A, "D1")],
        }
        for name, choices in cases.items():
            with self.subTest(name), self.assertRaises(InvalidPlan):
                self.change(plan, *choices)

    def test_check_plan_detects_changes_before_approval(self):
        plan = self.recommend([job("A", at(9))])
        check_plan(plan, self.jobs, self.drivers, self.rules, ())

        absent = [replace(d, available=False) for d in self.drivers]
        busy = [ConfirmedAssignment("D1", Terminal.T1, BusyInterval(B, at(9), at(10)))]
        cases = {
            "취소": ([], self.drivers, ()),
            "시간 변경": ([job("A", at(11))], self.drivers, ()),
            "결근": (self.jobs, absent, ()),
            "새 일정": (self.jobs, self.drivers, busy),
        }
        for name, (jobs, drivers, confirmed) in cases.items():
            with self.subTest(name), self.assertRaises(InvalidPlan):
                check_plan(plan, jobs, drivers, self.rules, confirmed)

    def test_check_plan_detects_terminal_change(self):
        # 시간은 그대로여도 배정의 터미널이 작업의 터미널과 다르면 막는다.
        # (기준값은 터미널마다 이동 시간이 달라서 배정 구간을 그대로 두고 터미널만 바꾼 표로 확인)
        plan = self.recommend([job("A", at(9))])
        [only] = plan.recommendations
        other = replace(only, assignment=replace(only.assignment, terminal=Terminal.T2))
        with self.assertRaises(InvalidPlan):
            check_plan(
                replace(plan, recommendations=(other,)),
                self.jobs,
                self.drivers,
                self.rules,
                (),
            )
        check_plan(plan, self.jobs, self.drivers, self.rules, ())


class AbsenceTest(TestCase):
    def test_only_later_jobs_of_the_driver_are_released(self):
        def assigned(number, driver_id, start):
            interval = BusyInterval(JobKey(number, Leg.INTAKE), start, at(20))
            detail = ConfirmedAssignment(driver_id, Terminal.T1, interval)
            return Assignment(number, detail, "M1")

        done, later, other = (
            assigned("1", "D1", at(8)),
            assigned("2", "D1", at(12)),
            assigned("3", "D2", at(12)),
        )
        released = release_absent_driver("D1", at(12), [done, later, other])
        self.assertEqual(released, [later])
        self.assertEqual(
            [a.is_active for a in (done, later, other)], [True, False, True]
        )

    def test_already_released_job_is_skipped(self):
        interval = BusyInterval(A, at(12), at(13))
        detail = ConfirmedAssignment("D1", Terminal.T1, interval)
        assignment = Assignment("1", detail, "M1")
        assignment.release()
        self.assertEqual(release_absent_driver("D1", at(9), [assignment]), [])

    def test_only_the_absent_driver_is_marked_unavailable(self):
        roster = [DriverAvailability("D1", True), DriverAvailability("D2", True)]
        self.assertEqual(
            mark_absent("D1", roster),
            [DriverAvailability("D1", False), DriverAvailability("D2", True)],
        )

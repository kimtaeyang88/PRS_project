from dataclasses import replace
from datetime import datetime, timedelta
from unittest import TestCase

from features.driver.domain.driver import (
    ConfirmedAssignment,
    DriverAvailability,
    WorkWindow,
)
from features.driver.domain.enums import Leg, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.recommendation.chain_assignment import chain_unassigned
from features.driver.domain.rules import KST, PlanningRules
from features.driver.domain.service.assignment import recommend_assignments
from features.driver.domain.service.selection import JobCandidates, select_candidates

T1, T2 = Terminal.T1, Terminal.T2


def at(hour, minute=0):
    return datetime(2026, 12, 30, hour, minute, tzinfo=KST)


def job(name, leg, time, terminal=T1):
    return DriverJob(name, leg, terminal, time)


class ChainAssignmentTest(TestCase):
    def plan(self, jobs, driver_ids, confirmed=()):
        rules = PlanningRules()
        drivers = [DriverAvailability(d, True) for d in driver_ids]
        self.candidates = select_candidates(jobs, drivers, rules, confirmed).candidates
        plan = recommend_assignments(jobs, self.candidates, drivers, rules, confirmed)
        self.before = plan
        return chain_unassigned(plan, jobs, self.candidates, drivers, rules, confirmed)

    def summary(self, plan):
        return [
            (
                r.assignment.interval.job_key.reservation_id,
                r.assignment.driver_id,
                f"{r.assignment.interval.start:%H:%M}",
                f"{r.assignment.interval.end:%H:%M}",
            )
            for r in plan.recommendations
        ]

    def test_one_driver_does_release_then_intake(self):
        jobs = [job("OUT", Leg.RELEASE, at(9)), job("IN", Leg.INTAKE, at(9, 30))]
        plan = self.plan(jobs, ["D1"])
        self.assertEqual(len(self.before.unassigned_keys), 1)
        self.assertEqual(
            self.summary(plan),
            [("OUT", "D1", "08:43", "09:00"), ("IN", "D1", "09:00", "09:50")],
        )
        self.assertEqual((plan.unassigned_keys, len(plan.chains)), ((), 1))
        # 이어서 하는 두 작업 사이는 여유 시간으로 보지 않음
        self.assertEqual([r.gap for r in plan.recommendations], [None, None])

    def test_not_chained_when_drivers_are_enough(self):
        jobs = [job("OUT", Leg.RELEASE, at(9)), job("IN", Leg.INTAKE, at(9, 30))]
        plan = self.plan(jobs, ["D1", "D2"])
        self.assertEqual(plan.recommendations, self.before.recommendations)
        self.assertEqual((plan.unassigned_keys, plan.chains), ((), ()))

    def test_release_is_chained_to_one_intake_only(self):
        jobs = [
            job("OUT", Leg.RELEASE, at(9)),
            job("IN1", Leg.INTAKE, at(9, 30)),
            job("IN2", Leg.INTAKE, at(9, 35)),
        ]
        plan = self.plan(jobs, ["D1"])
        self.assertEqual((len(plan.chains), len(plan.unassigned_keys)), (1, 1))

    def test_unassigned_release_can_be_chained_too(self):
        jobs = [job("OUT", Leg.RELEASE, at(9)), job("IN", Leg.INTAKE, at(9, 5))]
        plan = self.plan(jobs, ["D1"])
        self.assertEqual(self.before.unassigned_keys, (JobKey("OUT", Leg.RELEASE),))
        self.assertEqual(plan.unassigned_keys, (JobKey("OUT", Leg.RELEASE),))
        later = replace(jobs[1], scheduled_at=at(9, 12))
        self.assertEqual(self.plan([jobs[0], later], ["D1"]).unassigned_keys, ())

    def test_keeps_gap_to_other_schedule(self):
        # 묶은 일정은 09:50 복귀, 같은 터미널 간격은 10분
        jobs = [job("OUT", Leg.RELEASE, at(9)), job("IN", Leg.INTAKE, at(9, 30))]
        for start, terminal, chained in (
            (at(10), T1, 1),
            (at(9, 59), T1, 0),
            (at(10), T2, 0),
            (at(10, 10), T2, 1),
        ):
            with self.subTest(start=start, terminal=terminal):
                interval = BusyInterval(
                    JobKey("OLD", Leg.INTAKE), start, start + timedelta(hours=1)
                )
                confirmed = [ConfirmedAssignment("D1", terminal, interval)]
                plan = self.plan(jobs, ["D1"], confirmed)
                self.assertEqual(len(plan.chains), chained)

    def test_chain_must_fit_inside_driver_window(self):
        # 묶은 일정은 08:43 출발, 09:50 복귀. 기사의 근무 구간 끝이 09:50이면 묶고 09:49면 묶지 않는다.
        # 선별은 IN 한 건을 이미 09:49 구간 밖으로 보므로, 묶기 판정만 따로 보도록 후보를 직접 만든다.
        out = job("OUT", Leg.RELEASE, at(9))
        intake = job("IN", Leg.INTAKE, at(9, 30))
        jobs = [out, intake]
        candidates = [
            JobCandidates(out.key, ("D1",)),
            JobCandidates(intake.key, ("D1",)),
        ]
        rules = PlanningRules()
        for end, chained in ((at(9, 50), 1), (at(9, 49), 0)):
            with self.subTest(end=end):
                drivers = [
                    DriverAvailability(
                        "D1", True, work_windows=(WorkWindow(at(5), end),)
                    )
                ]
                plan = recommend_assignments(jobs, candidates, drivers, rules)
                result = chain_unassigned(plan, jobs, candidates, drivers, rules)
                self.assertEqual(len(result.chains), chained)

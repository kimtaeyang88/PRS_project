from dataclasses import replace
from datetime import datetime
from unittest import TestCase

from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import AssignReason, Leg, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.recommendation.ai_adjustment import (
    AiStatus,
    adjustable_part,
    apply_ai_choices,
    can_adjust,
    can_retry,
    compare_plans,
)
from features.driver.domain.recommendation.chain_assignment import chain_unassigned
from features.driver.domain.recommendation.travel_times import FieldRules
from features.driver.domain.rules import KST
from features.driver.domain.selection.selection import JobCandidates
from features.driver.domain.service.adjustment import DriverChoice, InvalidPlan
from features.driver.domain.service.assignment import recommend_assignments


def at(hour, minute=0):
    return datetime(2026, 12, 30, hour, minute, tzinfo=KST)


class AiAdjustmentTest(TestCase):
    def setUp(self):
        # D1만 갈 수 있는 출고 + 입고는 묶고, 17:00 입고는 D1, D2 모두 가능
        out = DriverJob("OUT", Leg.RELEASE, Terminal.T1, at(9))
        intake = DriverJob("IN", Leg.INTAKE, Terminal.T1, at(9, 30))
        late = DriverJob("LATE", Leg.INTAKE, Terminal.T1, at(17))
        self.out, self.late = out.key, late.key
        self.jobs = [out, intake, late]
        self.candidates = [
            JobCandidates(out.key, ("D1",)),
            JobCandidates(intake.key, ("D1",)),
            JobCandidates(late.key, ("D1", "D2")),
        ]
        self.drivers = [DriverAvailability(d, True) for d in ("D1", "D2")]
        self.rules = FieldRules()
        plan = recommend_assignments(
            self.jobs, self.candidates, self.drivers, self.rules
        )
        self.plan = chain_unassigned(plan, self.jobs, self.candidates, self.rules)

    def apply(self, *choices):
        return apply_ai_choices(
            self.plan, choices, self.jobs, self.candidates, self.drivers, self.rules
        )

    def test_chained_jobs_are_not_given_to_ai(self):
        self.assertEqual(len(self.plan.chains), 1)
        free, candidates = adjustable_part(self.plan, self.candidates)
        self.assertEqual(
            [r.assignment.interval.job_key for r in free.recommendations], [self.late]
        )
        self.assertEqual([c.job_key for c in candidates], [self.late])

    def test_ai_is_needed_only_when_free_jobs_remain(self):
        self.assertTrue(can_adjust(self.plan))
        chained_only = tuple(
            r
            for r in self.plan.recommendations
            if r.assignment.interval.job_key != self.late
        )
        self.assertFalse(can_adjust(replace(self.plan, recommendations=chained_only)))

    def test_retry_is_limited(self):
        rules = FieldRules(max_ai_attempts=2)
        self.assertEqual([can_retry(n, rules) for n in (1, 2)], [True, False])

    def test_change_is_applied_and_chain_is_kept(self):
        changed = self.apply(DriverChoice(self.late, "D1", "변경"))
        late = next(
            r
            for r in changed.recommendations
            if r.assignment.interval.job_key == self.late
        )
        self.assertEqual(late.assignment.driver_id, "D1")
        self.assertIs(compare_plans(self.plan, changed), AiStatus.ADJUSTED)
        self.assertIs(compare_plans(self.plan, self.apply()), AiStatus.KEPT)
        self.assertIs(late.reason, AssignReason.AI_ADJUSTED)
        self.assertEqual(changed.chains, self.plan.chains)
        self.assertEqual(len(changed.recommendations), 3)

    def test_changing_a_chained_job_is_rejected(self):
        with self.assertRaises(InvalidPlan):
            self.apply(DriverChoice(self.out, "D2", "잘못된 변경"))

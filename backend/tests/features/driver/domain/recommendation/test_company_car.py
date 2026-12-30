from datetime import datetime
from unittest import TestCase

from features.driver.domain.driver import ConfirmedAssignment, DriverAvailability
from features.driver.domain.enums import AssignReason, Leg, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.recommendation.chain_assignment import chain_unassigned
from features.driver.domain.recommendation.company_car import (
    apply_company_car,
    suggest_company_car,
)
from features.driver.domain.recommendation.travel_times import FieldRules
from features.driver.domain.rules import KST
from features.driver.domain.service.assignment import (
    AssignmentPlan,
    recommend_assignments,
)
from features.driver.domain.service.schedule import possible_intervals
from features.driver.domain.service.selection import select_candidates


def at(hour, minute=0):
    return datetime(2026, 12, 30, hour, minute, tzinfo=KST)


class CompanyCarTest(TestCase):
    def setUp(self):
        # D1 한 명 : 09:00 출고 뒤 10:05 입고 2건 (셔틀로는 갈 수 없음)
        jobs = [
            DriverJob("OUT", Leg.RELEASE, Terminal.T1, at(9)),
            DriverJob("IN1", Leg.INTAKE, Terminal.T1, at(10, 5)),
            DriverJob("IN2", Leg.INTAKE, Terminal.T1, at(10, 5)),
        ]
        rules = FieldRules()
        drivers = [DriverAvailability("D1", True)]
        candidates = select_candidates(jobs, drivers, rules).candidates
        plan = recommend_assignments(jobs, candidates, drivers, rules)
        self.plan = chain_unassigned(plan, jobs, candidates, rules)
        self.suggestions = suggest_company_car(self.plan, jobs, drivers, rules)

    def test_suggestions_do_not_overlap_each_other(self):
        self.assertEqual(len(self.plan.unassigned_keys), 2)
        self.assertEqual(len(self.suggestions), 1)
        self.assertEqual(self.suggestions[0].interval.start, at(9, 53))

    def test_finds_driver_who_cannot_go_by_shuttle(self):
        # 확정된 09:00 출고에서 09:30에 돌아오면 셔틀(09:35 출발)은 여유 10분이 부족
        rules = FieldRules()
        drivers = [DriverAvailability("D1", True)]
        out = DriverJob("OUT", Leg.RELEASE, Terminal.T1, at(9))
        intake = DriverJob("IN", Leg.INTAKE, Terminal.T1, at(10, 5))
        confirmed = [
            ConfirmedAssignment("D1", Terminal.T1, possible_intervals(out, rules)[0])
        ]
        candidates = select_candidates([intake], drivers, rules, confirmed).candidates
        self.assertEqual(candidates[0].driver_ids, ())

        plan = AssignmentPlan((), (intake.key,))
        args = (plan, [intake], drivers, rules, confirmed)
        self.assertEqual([s.driver_id for s in suggest_company_car(*args)], ["D1"])
        self.assertEqual(suggest_company_car(*args, excluded_driver_ids=["D1"]), ())

    def test_only_approved_suggestion_is_added(self):
        key = self.suggestions[0].interval.job_key
        approved = apply_company_car(self.plan, self.suggestions, [key])
        self.assertEqual(len(approved.recommendations), 2)
        self.assertNotIn(key, approved.unassigned_keys)
        added = approved.recommendations[1]
        self.assertIs(added.reason, AssignReason.MANAGER_SELECTED)

        refused = apply_company_car(self.plan, self.suggestions, [])
        self.assertEqual(refused, self.plan)

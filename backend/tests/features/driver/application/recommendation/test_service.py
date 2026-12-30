from unittest import IsolatedAsyncioTestCase

from features.driver.application.recommendation.service import RecommendationService
from features.driver.domain.enums import AssignReason
from features.driver.domain.recommendation.travel_times import FieldRules
from features.driver.domain.service.adjustment import InvalidPlan
from tests.features.driver.recommendation_samples import (
    BAD_CHANGE,
    GOOD_CHANGE,
    OUT,
    A,
    FakeAdjuster,
    car_input,
    chain_input,
    drivers_of,
    sample_input,
)


class RecommendationServiceTest(IsolatedAsyncioTestCase):
    def test_recommends_by_rules(self):
        plan = RecommendationService(FieldRules()).recommend(sample_input())
        self.assertEqual(drivers_of(plan), {"A": "D1", "B": "D2"})

    async def test_ai_change_keeps_reason_and_comment(self):
        data = sample_input()
        service = RecommendationService(FieldRules(), FakeAdjuster(GOOD_CHANGE))
        plan = await service.adjust_with_ai(data, service.recommend(data))
        changed = next(
            r for r in plan.recommendations if r.assignment.driver_id == "D3"
        )
        self.assertEqual(drivers_of(plan), {"A": "D3", "B": "D2"})
        self.assertIs(changed.reason, AssignReason.AI_ADJUSTED)
        self.assertEqual(changed.comment, GOOD_CHANGE[0].comment)

    async def test_ai_change_against_rules_is_rejected(self):
        data = sample_input()
        service = RecommendationService(FieldRules(), FakeAdjuster(BAD_CHANGE))
        with self.assertRaises(InvalidPlan):
            await service.adjust_with_ai(data, service.recommend(data))

    async def test_ai_does_not_see_or_change_chained_jobs(self):
        data = chain_input()
        adjuster = FakeAdjuster([])
        service = RecommendationService(FieldRules(), adjuster)
        plan = service.recommend(data)
        self.assertEqual(len(plan.chains), 1)
        self.assertEqual(await service.adjust_with_ai(data, plan), plan)
        self.assertEqual(adjuster.received_jobs, [()])

    def test_company_car_is_suggested_and_applied(self):
        data = car_input()
        service = RecommendationService(FieldRules())
        plan = service.recommend(data)
        suggestions = service.suggest_company_car(data, plan)
        self.assertEqual(plan.unassigned_keys, (A,))
        self.assertEqual([s.interval.job_key for s in suggestions], [A])
        applied = service.apply_company_car(data, plan, suggestions, [A])
        self.assertEqual(drivers_of(applied), {"OUT": "D1", "A": "D1"})
        self.assertEqual(applied.unassigned_keys, ())
        refused = service.apply_company_car(data, plan, suggestions, [])
        self.assertEqual(
            (refused.unassigned_keys, len(refused.recommendations)), ((A,), 1)
        )
        self.assertEqual(refused.recommendations[0].assignment.interval.job_key, OUT)

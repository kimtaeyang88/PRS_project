from unittest import IsolatedAsyncioTestCase

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from features.driver.application.recommendation.ports import PlanAdjustError
from features.driver.application.recommendation.results import RecommendationInput
from features.driver.application.recommendation.service import RecommendationService
from features.driver.domain.recommendation.ai_adjustment import AiStatus
from features.driver.domain.recommendation.travel_times import FieldRules
from features.driver.infrastructure.langgraph.recommendation.checkpoint import (
    create_serializer,
)
from features.driver.infrastructure.langgraph.recommendation.graph import (
    build_recommendation_graph,
)
from tests.features.driver.recommendation_samples import (
    BAD_CHANGE,
    GOOD_CHANGE,
    A,
    FakeAdjuster,
    car_input,
    chain_input,
    drivers_of,
    sample_input,
)

BY_RULES = {"A": "D1", "B": "D2"}


async def run(adjuster=None, data=None):
    rules = FieldRules(max_ai_attempts=2)
    graph = build_recommendation_graph(RecommendationService(rules, adjuster))
    return await graph.ainvoke({"data": data or sample_input()})


class RecommendationGraphTest(IsolatedAsyncioTestCase):
    async def test_without_ai_uses_rules_only(self):
        result = await run()
        self.assertEqual(drivers_of(result["plan"]), BY_RULES)
        self.assertIs(result["ai_status"], AiStatus.OFF)

    async def test_ai_keeps_plan(self):
        result = await run(FakeAdjuster([]))
        self.assertEqual(drivers_of(result["plan"]), BY_RULES)
        self.assertIs(result["ai_status"], AiStatus.KEPT)

    async def test_ai_changes_driver(self):
        result = await run(FakeAdjuster(GOOD_CHANGE))
        self.assertEqual(drivers_of(result["plan"]), {"A": "D3", "B": "D2"})
        self.assertIs(result["ai_status"], AiStatus.ADJUSTED)

    async def test_retry_tells_ai_what_was_wrong(self):
        adjuster = FakeAdjuster(BAD_CHANGE, GOOD_CHANGE)
        result = await run(adjuster)
        self.assertEqual(adjuster.received_problems[0], ())
        self.assertIn("A 입고", adjuster.received_problems[1][0])
        self.assertIs(result["ai_status"], AiStatus.ADJUSTED)
        self.assertEqual((result["ai_attempts"], result["problems"]), (2, ()))

    async def test_rule_plan_remains_when_ai_keeps_failing(self):
        adjuster = FakeAdjuster(PlanAdjustError("응답 없음"), BAD_CHANGE, GOOD_CHANGE)
        result = await run(adjuster)
        self.assertEqual(len(adjuster.received_problems), 2)
        self.assertEqual(drivers_of(result["plan"]), BY_RULES)
        self.assertIs(result["ai_status"], AiStatus.FAILED)

    async def test_no_jobs_skips_ai(self):
        adjuster = FakeAdjuster()
        result = await run(adjuster, RecommendationInput((), (), ()))
        self.assertEqual(result["plan"].recommendations, ())
        self.assertEqual(adjuster.received_problems, [])

    async def test_chained_plan_skips_ai_and_manager(self):
        adjuster = FakeAdjuster()
        result = await run(adjuster, chain_input())
        self.assertEqual(drivers_of(result["plan"]), {"OUT": "D1", "A": "D1"})
        self.assertEqual(adjuster.received_problems, [])
        self.assertNotIn("__interrupt__", result)

    async def test_waits_for_manager_to_approve_company_car(self):
        for approved, unassigned in (((A,), ()), ((), (A,))):
            with self.subTest(approved=approved):
                graph = build_recommendation_graph(
                    RecommendationService(FieldRules()),
                    InMemorySaver(serde=create_serializer()),
                )
                config = {"configurable": {"thread_id": "2026-12-30"}}
                paused = await graph.ainvoke({"data": car_input()}, config)
                asked = paused["__interrupt__"][0].value
                self.assertEqual([s.interval.job_key for s in asked], [A])
                self.assertEqual(paused["plan"].unassigned_keys, (A,))
                result = await graph.ainvoke(Command(resume=approved), config)
                self.assertEqual(result["plan"].unassigned_keys, unassigned)

    def test_saved_state_can_be_restored(self):
        data = chain_input()
        plan = RecommendationService(FieldRules()).recommend(data)
        state = {"data": data, "plan": plan, "ai_status": AiStatus.OFF}
        serializer = create_serializer()
        with self.assertNoLogs("langgraph", "WARNING"):
            restored = serializer.loads_typed(serializer.dumps_typed(state))
        # 저장하면 tuple이 list로 바뀌므로 안의 값만 비교
        after = restored["plan"]
        self.assertEqual(tuple(restored["data"].jobs), data.jobs)
        self.assertEqual(tuple(after.recommendations), plan.recommendations)
        self.assertEqual(tuple(after.chains), plan.chains)

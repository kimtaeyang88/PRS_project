from unittest import IsolatedAsyncioTestCase

from langgraph.checkpoint.memory import InMemorySaver

from features.driver.application.recommendation.ports import NotWaitingError
from features.driver.application.recommendation.service import RecommendationService
from features.driver.domain.recommendation.ai_adjustment import AiStatus
from features.driver.domain.recommendation.travel_times import FieldRules
from features.driver.infrastructure.langgraph.recommendation.checkpoint import (
    create_serializer,
)
from features.driver.infrastructure.langgraph.recommendation.engine import (
    LangGraphRecommendationEngine,
)
from tests.features.driver.recommendation_samples import (
    GOOD_CHANGE,
    A,
    FakeAdjuster,
    car_input,
    drivers_of,
    sample_input,
)


def create_engine(adjuster=None, saver=None):
    return LangGraphRecommendationEngine(
        RecommendationService(FieldRules(), adjuster),
        saver or InMemorySaver(serde=create_serializer()),
    )


class RecommendationEngineTest(IsolatedAsyncioTestCase):
    async def test_finishes_without_manager(self):
        progress = await create_engine(FakeAdjuster(GOOD_CHANGE)).run(
            "run-1", sample_input()
        )
        self.assertFalse(progress.is_waiting)
        self.assertIs(progress.ai_status, AiStatus.ADJUSTED)
        self.assertEqual(drivers_of(progress.plan), {"A": "D3", "B": "D2"})

    async def test_resumes_with_manager_answer(self):
        for approved, unassigned in (([A], ()), ([], (A,))):
            with self.subTest(approved=approved):
                saver = InMemorySaver(serde=create_serializer())
                waiting = await create_engine(saver=saver).run("run-1", car_input())
                self.assertTrue(waiting.is_waiting)
                self.assertEqual([s.interval.job_key for s in waiting.waiting_for], [A])

                # 보관한 곳이 같으면 다른 엔진에서도 이어갈 수 있음
                done = await create_engine(saver=saver).resume("run-1", approved)
                self.assertFalse(done.is_waiting)
                self.assertEqual(done.plan.unassigned_keys, unassigned)

    async def test_runs_are_kept_apart(self):
        engine = create_engine()
        await engine.run("run-1", car_input())
        await engine.run("run-2", car_input())
        await engine.resume("run-1", [A])
        done = await engine.resume("run-2", [])
        self.assertEqual(done.plan.unassigned_keys, (A,))

    async def test_run_again_replaces_waiting_recommendation(self):
        engine = create_engine()
        await engine.run("run-1", car_input())
        progress = await engine.run("run-1", sample_input())
        self.assertFalse(progress.is_waiting)
        with self.assertRaises(NotWaitingError):
            await engine.resume("run-1", [A])

    async def test_answer_is_rejected_when_not_waiting(self):
        engine = create_engine()
        with self.assertRaises(NotWaitingError):
            await engine.resume("unknown", [A])
        await engine.run("run-1", car_input())
        await engine.resume("run-1", [A])
        with self.assertRaises(NotWaitingError):
            await engine.resume("run-1", [A])

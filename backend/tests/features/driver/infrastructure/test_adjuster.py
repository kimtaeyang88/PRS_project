import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase

from features.driver.application.recommendation.ports import PlanAdjustError
from features.driver.application.recommendation.service import RecommendationService
from features.driver.domain.recommendation.travel_times import FieldRules
from features.driver.domain.service.adjustment import DriverChoice, InvalidPlan
from features.driver.infrastructure.adjuster import (
    LangChainPlanAdjuster,
)
from tests.features.driver.recommendation_samples import (
    BAD_CHANGE,
    A,
    FakeAdjuster,
    sample_input,
)


class FakeModel:
    """정해 둔 답을 돌려주는 가짜 AI 모델 (받은 내용을 기록)"""

    def __init__(self, answer):
        self._answer = answer
        self.messages = None

    def with_structured_output(self, schema):
        self._schema = schema
        return self

    async def ainvoke(self, messages):
        self.messages = messages
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._schema.model_validate({"changes": self._answer})


async def adjust(answer, problems=()):
    model = FakeModel(answer)
    data = sample_input()
    plan = RecommendationService(FieldRules()).recommend(data)
    adjuster = LangChainPlanAdjuster(model, FieldRules())
    result = await adjuster.adjust(plan, data.candidates, problems)
    return SimpleNamespace(choices=result, request=json.loads(model.messages[1][1]))


class LangChainPlanAdjusterTest(IsolatedAsyncioTestCase):
    async def test_number_is_turned_back_into_job(self):
        result = await adjust([{"job": 0, "driver_id": "D3", "reason": "분산"}])
        self.assertEqual(result.choices, [DriverChoice(A, "D3", "분산")])

    async def test_sends_numbers_and_times_only(self):
        result = await adjust([], ["겹침"])
        self.assertEqual(result.request["previous_problems"], ["겹침"])
        self.assertEqual(
            result.request["jobs"][0],
            {
                "job": 0,
                "driver_id": "D1",
                "terminal": "T1",
                "start": "08:30",
                "end": "09:20",
                "candidates": ["D1", "D2", "D3"],
            },
        )

    async def test_retry_reasons_do_not_contain_reservation_id(self):
        # 실제 규칙이 만든 거절 이유를 사용해 문구가 바뀌면 바로 알 수 있게 함
        data = sample_input()
        service = RecommendationService(FieldRules(), FakeAdjuster(BAD_CHANGE))
        with self.assertRaises(InvalidPlan) as caught:
            await service.adjust_with_ai(data, service.recommend(data))
        self.assertTrue(caught.exception.problems[0].startswith("A 입고 : "))

        result = await adjust([], [*caught.exception.problems, "비밀-9 출고 : 겹침"])
        sent = result.request["previous_problems"]
        self.assertEqual(sent, ["작업 0 : D2 기사의 다른 일정과 겹침", "겹침"])

    async def test_failures_become_plan_adjust_error(self):
        unknown_job = [{"job": 9, "driver_id": "D1", "reason": "없는 작업"}]
        for answer in (TimeoutError(), [{"wrong": 1}], unknown_job):
            with self.subTest(answer=answer), self.assertRaises(PlanAdjustError):
                await adjust(answer)

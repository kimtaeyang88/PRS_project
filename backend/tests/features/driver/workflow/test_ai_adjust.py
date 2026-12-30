"""기사 배정 흐름 안의 AI 조정: 규칙 추천 → AI 조정(다시 시도) → 결과가 흐름 전체에서 어떻게 이어지는지 확인

배치 추천을 단독 그래프로 따로 실행하던 때의 테스트(test_graph.py)를 흐름 그래프로 옮긴 것이다.
시나리오와 기대값은 그대로이고, 입력만 흐름의 가짜 저장소(workflow/samples.py)로 만든다.

sample_store(): 원래 테스트의 sample_input()과 같은 구조 (가능 기사 A (D1, D2, D3) / B (D2만))를
선별을 거쳐 같은 결과가 나오도록 만든 것. 기준값(기본값)으로 손계산한 값 (분):
- 입고 T1 09:00 : 셔틀 30분 전인 08:30 출발 → 가능 기사 D1, D2, D3 (D1·D3 근무 시작 08:28 이후)
- 입고 T2 09:00 : 셔틀 35분 전인 08:25 출발 → D1·D3은 근무 시작 08:28보다 앞이라 불가, D2(종일)만 가능
- 규칙 추천 : 가능 기사가 적은 B를 먼저 D2에, A는 목록 순서로 D1 → A D1, B D2
- BAD_CHANGE(A를 D2로) : B가 D2를 쓰고 있어 A가 겹침 → "A 입고 : D2 기사의 다른 일정과 겹침"
"""

from unittest import IsolatedAsyncioTestCase

from features.driver.application.dispatch import DispatchStage, DispatchTrigger
from features.driver.application.recommendation.ports import PlanAdjustError
from features.driver.domain.driver import DriverAvailability, WorkWindow
from features.driver.domain.enums import Shift, Terminal
from features.driver.domain.recommendation.ai_adjustment import AiStatus
from features.driver.infrastructure.langgraph.engine import LangGraphDispatchEngine
from tests.features.driver.recommendation_samples import (
    BAD_CHANGE,
    GOOD_CHANGE,
    FakeAdjuster,
    at,
    drivers_of,
)
from tests.features.driver.workflow.samples import (
    OUT,
    A,
    B,
    FakeStore,
    create_graph,
    drivers,
    job,
    request,
)

BY_RULES = {"A": "D1", "B": "D2"}


def sample_store() -> FakeStore:
    """A 입고 T1 09:00은 D1, D2, D3 / B 입고 T2 09:00은 D2만 갈 수 있는 저장소"""
    morning_late = (WorkWindow(at(8, 28), at(19)),)
    return FakeStore(
        jobs=[job(A, 9), job(B, 9, terminal=Terminal.T2)],
        availability=[
            DriverAvailability("D1", True, Shift.ALL_DAY, morning_late),
            DriverAvailability("D2", True, Shift.ALL_DAY),
            DriverAvailability("D3", True, Shift.ALL_DAY, morning_late),
        ],
    )


def same_day():
    return request(trigger=DispatchTrigger.SAME_DAY)


async def run(adjuster=None, store=None):
    """AI 조정을 연결한 흐름을 당일 흐름으로 끝까지 실행해 (진행 결과, 마지막 상태 값)을 돌려준다."""
    graph = create_graph(store or sample_store(), adjuster)
    progress = await LangGraphDispatchEngine(graph).run(same_day())
    state = await graph.aget_state({"configurable": {"thread_id": "run-1"}})
    return progress, state.values


class AiAdjustFlowTest(IsolatedAsyncioTestCase):
    async def test_AI가_바꿀_배정이_없다고_하면_규칙_추천이_그대로_남는다(self):
        progress, _ = await run(FakeAdjuster([]))
        self.assertIs(progress.stage, DispatchStage.DONE)
        self.assertEqual(drivers_of(progress.plan), BY_RULES)
        self.assertIs(progress.ai_status, AiStatus.KEPT)

    async def test_재시도에서는_AI에게_무엇이_틀렸는지_알려_준다(self):
        adjuster = FakeAdjuster(BAD_CHANGE, GOOD_CHANGE)
        progress, values = await run(adjuster)
        self.assertEqual(adjuster.received_problems[0], ())
        self.assertIn("A 입고", adjuster.received_problems[1][0])
        self.assertIs(progress.ai_status, AiStatus.ADJUSTED)
        # 보관소에서 읽은 상태라 tuple이 list로 돌아오므로 tuple로 바꿔 비교
        self.assertEqual((values["ai_attempts"], tuple(values["problems"])), (2, ()))

    async def test_AI가_계속_실패하면_규칙_추천이_남는다(self):
        # 기준값의 최대 시도 횟수 2번까지만 부르고 멈춘다 (세 번째 답은 쓰이지 않음)
        adjuster = FakeAdjuster(PlanAdjustError("응답 없음"), BAD_CHANGE, GOOD_CHANGE)
        progress, _ = await run(adjuster)
        self.assertEqual(len(adjuster.received_problems), 2)
        self.assertEqual(drivers_of(progress.plan), BY_RULES)
        self.assertIs(progress.ai_status, AiStatus.FAILED)

    async def test_작업이_없으면_AI를_부르지_않는다(self):
        adjuster = FakeAdjuster()
        progress, _ = await run(adjuster, FakeStore(availability=drivers("D1")))
        self.assertIs(progress.stage, DispatchStage.DONE)
        self.assertEqual(progress.plan.recommendations, ())
        self.assertEqual(adjuster.received_problems, [])

    async def test_묶어서_배정한_추천은_AI_조정과_회사_차량_질문을_건너뛴다(self):
        # D1 한 명 : 09:00 출고 뒤 09:30 입고 → 묶어야만 둘 다 가능
        store = FakeStore(jobs=[job(OUT, 9), job(A, 9, 30)], availability=drivers("D1"))
        adjuster = FakeAdjuster()
        progress, _ = await run(adjuster, store)
        self.assertIs(progress.stage, DispatchStage.DONE)
        self.assertFalse(progress.is_waiting)
        self.assertEqual(drivers_of(progress.plan), {"OUT": "D1", "A": "D1"})
        self.assertEqual(adjuster.received_problems, [])

"""기사 배정 흐름: 인원 예측 → 가능 기사 선별 → 배치 추천이 한 그래프로 이어지는지 확인

작은 샘플은 tests/features/driver/workflow/samples.py (코드로 만든 데이터, 가짜 저장소, AI 조정 없음).
기준값(PlanningRules 기본값, 평소 도로)으로 손계산한 값:
- 출고 T1 : 준비 5 + 이동 12 = 17분 전 출발, 셔틀 복귀 30분 → 점유 47분 (09:00 약속이면 08:43~09:30)
- 입고 T1 : 셔틀 30분 전 출발, 복귀 20분 → 점유 50분 (10:05 약속이면 09:35~10:25)
- 앞 일정 끝(09:30)과 다음 출발(09:35)의 간격 5분 < 최소 간격 10분 → 한 기사가 둘 다 갈 수 없음
"""

from dataclasses import fields, is_dataclass
from enum import Enum
from itertools import product
from unittest import IsolatedAsyncioTestCase

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from features.driver.application.dispatch import (
    DispatchRequest,
    DispatchStage,
    DispatchTrigger,
    NotWaitingError,
)
from features.driver.application.recommendation.ports import (
    NotWaitingError as RecommendationNotWaitingError,
)
from features.driver.application.selection.handoff import IssueCode
from features.driver.domain.enums import AssignmentStatus, Leg, Shift, Terminal, Traffic
from features.driver.domain.job import JobKey
from features.driver.domain.recommendation.ai_adjustment import AiStatus
from features.driver.domain.rules import PlanningRules
from features.driver.infrastructure.langgraph.engine import LangGraphDispatchEngine
from features.driver.infrastructure.langgraph.recommendation.checkpoint import (
    create_serializer,
)
from features.driver.infrastructure.langgraph.state import DispatchState
from tests.features.driver.recommendation_samples import (
    GOOD_CHANGE,
    FakeAdjuster,
    at,
    drivers_of,
)
from tests.features.driver.workflow.samples import (
    DAY,
    OUT,
    A,
    B,
    FakeStore,
    Z,
    car_store,
    create_engine,
    create_graph,
    drivers,
    job,
    plain_store,
    request,
    saved,
)


def planned(plan) -> dict[JobKey, str]:
    """추천표의 작업 → 기사"""
    return {
        r.assignment.interval.job_key: r.assignment.driver_id
        for r in plan.recommendations
    }


class HappyPathTest(IsolatedAsyncioTestCase):
    async def test_전날_흐름은_인원_확정과_회사_차량_승인에서_멈추고_끝까지_간다(self):
        engine = create_engine(car_store())

        first = await engine.run(request())
        # 인원 예측만 끝났고 선별·추천은 아직
        self.assertIs(first.stage, DispatchStage.CONFIRM_HEADCOUNT)
        self.assertIsNotNone(first.forecast)
        self.assertIsNone(first.plan)
        self.assertEqual(
            set(first.waiting_for),
            {"need_min", "need_max", "complete", "normal_complete", "busy_complete"},
        )
        self.assertTrue(first.is_waiting)

        second = await engine.resume("run-1", 1)
        # D1 한 명이 출고 OUT을 맡고 입고 A는 회사 차량 제안
        self.assertIs(second.stage, DispatchStage.APPROVE_COMPANY_CAR)
        self.assertEqual([s.interval.job_key for s in second.waiting_for], [A])
        self.assertEqual(planned(second.plan), {OUT: "D1"})
        self.assertEqual(second.plan.unassigned_keys, (A,))
        self.assertEqual(second.warnings, ())

        done = await engine.resume("run-1", [A])
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertFalse(done.is_waiting)
        self.assertFalse(done.stale)
        self.assertEqual(done.plan.unassigned_keys, ())
        self.assertEqual(set(planned(done.plan)), {OUT, A})
        self.assertIsNotNone(done.forecast)

    async def test_회사_차량을_거절하면_작업이_미배정으로_남는다(self):
        engine = create_engine(car_store())
        await engine.run(request())
        await engine.resume("run-1", 1)
        done = await engine.resume("run-1", [])
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertEqual(done.plan.unassigned_keys, (A,))

    async def test_회사_차량_제안이_없으면_인원_확정_뒤에_바로_끝난다(self):
        engine = create_engine(plain_store())
        await engine.run(request())
        done = await engine.resume("run-1", 3)
        self.assertIs(done.stage, DispatchStage.DONE)
        # A는 D1, B는 같은 시각이라 D1을 쓸 수 없어 목록 순서로 D2
        self.assertEqual(drivers_of(done.plan), {"A": "D1", "B": "D2"})
        self.assertEqual(done.plan.unassigned_keys, ())
        self.assertIs(done.ai_status, AiStatus.OFF)

    async def test_AI_조정은_연결되어_있을_때만_돈다(self):
        adjuster = FakeAdjuster(GOOD_CHANGE)
        engine = create_engine(plain_store(), adjuster)
        done = await engine.run(request(trigger=DispatchTrigger.SAME_DAY))
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertIs(done.ai_status, AiStatus.ADJUSTED)
        self.assertEqual(drivers_of(done.plan), {"A": "D3", "B": "D2"})
        self.assertEqual(len(adjuster.received_jobs), 1)

    async def test_확정_인원이_출근_가능_기사보다_많으면_알림만_남기고_계속한다(self):
        engine = create_engine(plain_store())  # 출근 가능 기사 3명
        await engine.run(request())
        done = await engine.resume("run-1", 5)
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertEqual(
            done.warnings, ("출근 가능한 기사 3명이 확정 인원 5명보다 적습니다.",)
        )
        self.assertEqual(done.plan.unassigned_keys, ())

    async def test_확정_인원이_같거나_적으면_알림이_없다(self):
        for confirmed in (0, 2, 3):
            with self.subTest(confirmed=confirmed):
                engine = create_engine(plain_store())
                await engine.run(request())
                done = await engine.resume("run-1", confirmed)
                self.assertEqual(done.warnings, ())


class InputErrorTest(IsolatedAsyncioTestCase):
    def store(self) -> FakeStore:
        return plain_store()

    async def stop_at_review(self, store=None):
        store = store or self.store()
        engine = create_engine(store)
        await engine.run(request(excluded_driver_ids=frozenset({"D404"})))
        progress = await engine.resume("run-1", 3)
        return store, engine, progress

    async def test_입력_오류가_있으면_오류를_보여_주며_멈춘다(self):
        _, _, progress = await self.stop_at_review()
        self.assertIs(progress.stage, DispatchStage.REVIEW_INPUT)
        self.assertEqual(
            [e.code for e in progress.errors], [IssueCode.UNKNOWN_EXCLUDED_DRIVER]
        )
        self.assertEqual(progress.waiting_for, progress.errors)
        self.assertEqual(progress.errors[0].ref, "D404")
        self.assertIsNone(progress.plan)  # 추천은 하지 않음

    async def test_cancel이면_추천_없이_끝난다(self):
        _, engine, _ = await self.stop_at_review()
        done = await engine.resume("run-1", "cancel")
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertIsNone(done.plan)
        self.assertEqual(
            [e.code for e in done.errors], [IssueCode.UNKNOWN_EXCLUDED_DRIVER]
        )
        with self.assertRaises(NotWaitingError):
            await engine.resume("run-1", "retry")

    async def test_retry는_선별을_다시_하고_오류가_그대로면_다시_멈춘다(self):
        store, engine, _ = await self.stop_at_review()
        before = store.availability_reads
        again = await engine.resume("run-1", "retry")
        self.assertEqual(store.availability_reads, before + 1)  # 저장소를 다시 읽음
        self.assertIs(again.stage, DispatchStage.REVIEW_INPUT)
        self.assertEqual(len(again.errors), 1)

    async def test_retry로_오류가_풀리면_추천까지_간다(self):
        store, engine, _ = await self.stop_at_review()
        store.roster.add("D404")  # 기사 명단에 D404가 들어옴
        done = await engine.resume("run-1", "retry")
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertEqual(done.errors, ())
        self.assertEqual(drivers_of(done.plan), {"A": "D1", "B": "D2"})

    async def test_retry한_뒤에도_인원_확정_알림은_쌓이지_않는다(self):
        store, engine, _ = await self.stop_at_review()
        store.roster.add("D404")
        # 확정 인원 3명(첫 답)에 출근 가능 기사 3명이라 알림 없음
        done = await engine.resume("run-1", "retry")
        self.assertEqual(done.warnings, ())

    async def test_입력_오류_흐름의_알림은_재선별로_갱신된다(self):
        store = self.store()
        engine = create_engine(store)
        await engine.run(request(excluded_driver_ids=frozenset({"D404"})))
        stopped = await engine.resume(
            "run-1", 5
        )  # 출근 가능 3명 < 5명이지만 오류라 알림 없음
        self.assertEqual(stopped.warnings, ())
        store.roster.add("D404")
        done = await engine.resume("run-1", "retry")
        self.assertEqual(len(done.warnings), 1)  # 오류가 풀린 선별에서 한 번만


class CompanyCodeTest(IsolatedAsyncioTestCase):
    """가맹점 코드 규칙(영문 대문자 2자리)에 맞지 않는 요청은 입력 오류로 review_input에서 멈춘다."""

    BAD = ("aa", "ABC", "A1", "AA1", "A", "")

    def bad_request(self, company_id, trigger):
        return DispatchRequest("run-1", company_id, DAY, trigger)

    async def test_당일_흐름은_선별에서_입력_오류로_멈춘다(self):
        for company_id in self.BAD:
            with self.subTest(company_id=company_id):
                store = plain_store()
                stopped = await create_engine(store).run(
                    self.bad_request(company_id, DispatchTrigger.SAME_DAY)
                )
                self.assertIs(stopped.stage, DispatchStage.REVIEW_INPUT)
                self.assertEqual(
                    [(e.code, e.ref) for e in stopped.errors],
                    [(IssueCode.INVALID_REQUEST, "company_id")],
                )
                self.assertIsNone(stopped.plan)
                # 요청이 잘못이면 선별은 저장소를 읽지 않는다
                self.assertEqual(store.availability_reads, 0)

    async def test_전날_흐름은_인원_확정_뒤_선별에서_입력_오류로_멈춘다(self):
        for company_id in self.BAD:
            with self.subTest(company_id=company_id):
                engine = create_engine(plain_store())
                first = await engine.run(
                    self.bad_request(company_id, DispatchTrigger.DAY_AHEAD)
                )
                self.assertIs(first.stage, DispatchStage.CONFIRM_HEADCOUNT)
                stopped = await engine.resume("run-1", 3)
                self.assertIs(stopped.stage, DispatchStage.REVIEW_INPUT)
                self.assertEqual(
                    [(e.code, e.ref) for e in stopped.errors],
                    [(IssueCode.INVALID_REQUEST, "company_id")],
                )
                self.assertIsNone(stopped.plan)

    async def test_cancel이면_추천_없이_끝나고_retry는_다시_멈춘다(self):
        engine = create_engine(plain_store())
        await engine.run(self.bad_request("aa", DispatchTrigger.SAME_DAY))
        again = await engine.resume("run-1", "retry")
        self.assertIs(again.stage, DispatchStage.REVIEW_INPUT)
        done = await engine.resume("run-1", "cancel")
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertIsNone(done.plan)
        self.assertEqual([e.code for e in done.errors], [IssueCode.INVALID_REQUEST])

    async def test_규칙에_맞는_코드는_끝까지_간다(self):
        for company_id in ("AA", "ZZ"):
            with self.subTest(company_id=company_id):
                done = await create_engine(plain_store()).run(
                    self.bad_request(company_id, DispatchTrigger.SAME_DAY)
                )
                self.assertIs(done.stage, DispatchStage.DONE)
                self.assertEqual(done.errors, ())


class ZeroCandidateTest(IsolatedAsyncioTestCase):
    async def test_가능_기사가_0명인_작업은_추천_결과의_미배정에_나온다(self):
        # D1은 오전 근무뿐이라 15:00 입고 Z에는 후보가 없다.
        store = FakeStore(
            jobs=[job(A, 9), job(Z, 15)],
            availability=drivers("D1", shift=Shift.MORNING),
        )
        engine = create_engine(store)
        done = await engine.run(request(trigger=DispatchTrigger.SAME_DAY))
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertEqual(planned(done.plan), {A: "D1"})
        self.assertEqual(done.plan.unassigned_keys, (Z,))


class SameDayTest(IsolatedAsyncioTestCase):
    async def test_인원_예측_없이_선별부터_시작해_대상_작업만_추천한다(self):
        store = plain_store()  # A, B 09:00
        engine = create_engine(store)
        done = await engine.run(
            request(trigger=DispatchTrigger.SAME_DAY, target_job_keys=frozenset({B}))
        )
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertIsNone(done.forecast)
        # B만 선별했으므로 D1이 B를 맡고 A는 추천표에 없다.
        self.assertEqual(planned(done.plan), {B: "D1"})
        self.assertEqual(done.plan.unassigned_keys, ())
        # 작업 저장소는 선별에서 한 번만 읽음 (전날 흐름은 인원 예측까지 두 번)
        self.assertEqual(store.job_reads, 1)

    async def test_대상_작업을_주지_않으면_그날_작업_전부를_추천한다(self):
        done = await create_engine(plain_store()).run(
            request(trigger=DispatchTrigger.SAME_DAY)
        )
        self.assertEqual(planned(done.plan), {A: "D1", B: "D2"})

    async def test_당일_결원은_후보에서_빠진다(self):
        done = await create_engine(plain_store()).run(
            request(
                trigger=DispatchTrigger.SAME_DAY,
                excluded_driver_ids=frozenset({"D1"}),
            )
        )
        # D1이 빠져 A는 D2, B는 D3
        self.assertEqual(planned(done.plan), {A: "D2", B: "D3"})

    async def test_대상_작업이_그날_작업에_없으면_입력_오류로_멈춘다(self):
        engine = create_engine(plain_store())
        stopped = await engine.run(
            request(
                trigger=DispatchTrigger.SAME_DAY,
                target_job_keys=frozenset({JobKey("R404", Leg.INTAKE)}),
            )
        )
        self.assertIs(stopped.stage, DispatchStage.REVIEW_INPUT)
        self.assertEqual(
            [e.code for e in stopped.errors], [IssueCode.UNKNOWN_TARGET_JOB]
        )

    async def test_전날_흐름은_인원_예측에서_작업을_한_번_더_읽는다(self):
        store = plain_store()
        engine = create_engine(store)
        await engine.run(request())
        self.assertEqual(store.job_reads, 1)  # 인원 예측
        await engine.resume("run-1", 3)
        self.assertEqual(store.job_reads, 2)  # 선별


class TrafficTest(IsolatedAsyncioTestCase):
    """
    같은 일정이 평소에는 한 기사로 되고 막힐 때는 안 되는지로 기준값이 선별·추천에 가는지 확인

    D1 한 명, 출고 T1 09:00 → 입고 T1 10:15 (손계산, 분)
    - 평소 : 출고 점유 08:43~09:30, 입고는 셔틀 30분 전인 09:45 출발 → 간격 15분 ≥ 10분이라 한 기사로 가능
    - 막힐 때 : 출고 준비 5 + 이동 15 = 20분 전인 08:40 출발, 셔틀 복귀 40분 → 09:40까지 점유,
      입고는 셔틀 40분 전인 09:35 출발 → 앞 일정이 끝나기 전이라 불가
    """

    def store(self) -> FakeStore:
        return FakeStore(jobs=[job(OUT, 9), job(A, 10, 15)], availability=drivers("D1"))

    async def test_평소에는_한_기사가_둘_다_맡는다(self):
        done = await create_engine(self.store()).run(
            request(trigger=DispatchTrigger.SAME_DAY)
        )
        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertEqual(planned(done.plan), {OUT: "D1", A: "D1"})

    async def test_막힐_때는_입고가_미배정이_되어_회사_차량을_묻는다(self):
        progress = await create_engine(self.store()).run(
            request(trigger=DispatchTrigger.SAME_DAY, traffic=Traffic.CONGESTED)
        )
        self.assertIs(progress.stage, DispatchStage.APPROVE_COMPANY_CAR)
        self.assertEqual(planned(progress.plan), {OUT: "D1"})
        self.assertEqual(progress.plan.unassigned_keys, (A,))

    async def test_인원_예측은_도로_상황에_따라_이동_기준을_바꾼다(self):
        # 평소 입고 T1 20분 → 막힐 때 +5분, 출고 T1 12분 → +3분 (TravelRules.busy)
        for traffic, congested, intake, release in (
            (Traffic.NORMAL, False, 20, 12),
            (Traffic.CONGESTED, True, 25, 15),
        ):
            with self.subTest(traffic=traffic):
                progress = await create_engine(car_store()).run(
                    request(traffic=traffic)
                )
                rules = progress.forecast["rules"]
                self.assertEqual(rules["congested"], congested)
                self.assertEqual(rules["intake_t1"], intake)
                self.assertEqual(rules["release_t1"], release)

    async def test_상태의_기준값은_요청의_도로_상황을_따른다(self):
        for traffic in (Traffic.NORMAL, Traffic.CONGESTED):
            with self.subTest(traffic=traffic):
                graph = create_graph(car_store())
                await LangGraphDispatchEngine(graph).run(request(traffic=traffic))
                state = await graph.aget_state(config())
                self.assertIs(state.values["rules"].traffic, traffic)


def config(run_id="run-1"):
    return {"configurable": {"thread_id": run_id}}


class NotWaitingTest(IsolatedAsyncioTestCase):
    async def test_모르는_실행에_답하면_NotWaitingError다(self):
        with self.assertRaises(NotWaitingError):
            await create_engine(plain_store()).resume("unknown", 3)

    async def test_끝난_실행에_답하면_NotWaitingError다(self):
        engine = create_engine(plain_store())
        await engine.run(request())
        await engine.resume("run-1", 3)
        for answer in (3, "retry", [A]):
            with self.subTest(answer=answer), self.assertRaises(NotWaitingError):
                await engine.resume("run-1", answer)

    async def test_당일_흐름처럼_바로_끝난_실행도_NotWaitingError다(self):
        engine = create_engine(plain_store())
        await engine.run(request(trigger=DispatchTrigger.SAME_DAY))
        with self.assertRaises(NotWaitingError):
            await engine.resume("run-1", [])

    async def test_NotWaitingError는_추천_포트의_것을_다시_쓴다(self):
        self.assertIs(NotWaitingError, RecommendationNotWaitingError)


class AnswerCheckTest(IsolatedAsyncioTestCase):
    """멈춘 곳에 맞지 않는 답은 ValueError이고, 흐름은 그대로 멈춰 있다."""

    async def test_인원_확정은_0_이상의_정수만_받는다(self):
        engine = create_engine(plain_store())
        await engine.run(request())
        for answer in ("3", 2.5, True, -1, None, [3]):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                await engine.resume("run-1", answer)
        done = await engine.resume("run-1", 3)  # 아직 같은 자리에서 기다리고 있음
        self.assertIs(done.stage, DispatchStage.DONE)

    async def test_입력_오류_확인은_retry와_cancel만_받는다(self):
        engine = create_engine(plain_store())
        await engine.run(request(excluded_driver_ids=frozenset({"D404"})))
        await engine.resume("run-1", 3)
        for answer in ("later", "RETRY", 1, None, ["retry"]):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                await engine.resume("run-1", answer)
        done = await engine.resume("run-1", "cancel")
        self.assertIs(done.stage, DispatchStage.DONE)

    async def test_회사_차량_승인은_JobKey_목록만_받는다(self):
        engine = create_engine(car_store())
        await engine.run(request())
        await engine.resume("run-1", 1)
        for answer in ("A", ["A"], 1, None, {A: True}):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                await engine.resume("run-1", answer)
        done = await engine.resume("run-1", (A,))  # 튜플과 집합도 목록으로 받음
        self.assertEqual(done.plan.unassigned_keys, ())

    async def test_같은_run_id로_다시_시작할_수_없다(self):
        engine = create_engine(plain_store())
        await engine.run(request())
        with self.assertRaises(ValueError):
            await engine.run(request())
        # 멈춘 흐름은 그대로 이어진다.
        done = await engine.resume("run-1", 3)
        self.assertIs(done.stage, DispatchStage.DONE)

    async def test_실행은_run_id마다_따로_멈춘다(self):
        engine = create_engine(car_store())
        await engine.run(request("run-1"))
        await engine.run(request("run-2"))
        await engine.resume("run-1", 1)
        second = await engine.resume("run-2", 1)
        self.assertIs(second.stage, DispatchStage.APPROVE_COMPANY_CAR)
        done = await engine.resume("run-1", [A])
        self.assertEqual(done.plan.unassigned_keys, ())
        rejected = await engine.resume("run-2", [])
        self.assertEqual(rejected.plan.unassigned_keys, (A,))


class StaleTest(IsolatedAsyncioTestCase):
    """회사 차량 승인을 기다리는 사이 저장소의 확정 일정이 바뀌면 승인을 반영하지 않고 끝낸다."""

    async def stop_at_approval(self, store):
        engine = create_engine(store)
        await engine.run(request())
        waiting = await engine.resume("run-1", 1)
        self.assertIs(waiting.stage, DispatchStage.APPROVE_COMPANY_CAR)
        return engine, waiting

    async def test_새_확정_일정이_생기면_stale로_끝난다(self):
        store = car_store()
        engine, waiting = await self.stop_at_approval(store)
        # 다른 예약 X를 D1에게 확정한 배정이 저장됨
        store.assignments.append(saved(JobKey("X", Leg.INTAKE), "D1", at(12), at(13)))

        done = await engine.resume("run-1", [A])

        self.assertIs(done.stage, DispatchStage.DONE)
        self.assertTrue(done.stale)
        # 승인을 반영하지 않아 A는 미배정 그대로이고 저장도 하지 않음 (FakeStore.save_all은 호출되면 실패)
        self.assertEqual(done.plan.unassigned_keys, (A,))
        self.assertEqual(done.plan, waiting.plan)

    async def test_있던_확정_일정이_해제돼도_stale이다(self):
        # 시작 때 D1의 X(12:00~13:00)가 확정이어서 선별과 추천이 그것을 반영함
        existing = saved(JobKey("X", Leg.INTAKE), "D1", at(12), at(13))
        store = car_store()
        store.assignments.append(existing)
        engine, _ = await self.stop_at_approval(store)
        existing.release()

        done = await engine.resume("run-1", [A])

        self.assertTrue(done.stale)
        self.assertEqual(done.plan.unassigned_keys, (A,))

    async def test_해제된_배정이_생기거나_확정_일정이_그대로면_stale이_아니다(self):
        store = car_store()
        engine, _ = await self.stop_at_approval(store)
        released = saved(
            JobKey("X", Leg.INTAKE), "D1", at(12), at(13), AssignmentStatus.RELEASED
        )
        store.assignments.append(released)  # 해제된 배정은 확정 일정이 아님

        done = await engine.resume("run-1", [A])

        self.assertFalse(done.stale)
        self.assertEqual(done.plan.unassigned_keys, ())

    async def test_거절해도_확정_일정이_바뀌었으면_stale이다(self):
        store = car_store()
        engine, _ = await self.stop_at_approval(store)
        store.assignments.append(saved(JobKey("X", Leg.INTAKE), "D1", at(12), at(13)))
        done = await engine.resume("run-1", [])
        self.assertTrue(done.stale)


def norm_key(key):
    """dict 키는 enum이 str로 돌아오므로(값과 해시는 같아 조회는 됨) 값만 비교한다."""
    if isinstance(key, tuple):
        return tuple(norm_key(k) for k in key)
    return key.value if isinstance(key, Enum) else key


def norm(value):
    """저장하면 tuple이 list로 돌아오므로 list와 tuple을 같게 보고, 값의 타입은 그대로 비교하는 형태로 바꿈"""
    if is_dataclass(value) and not isinstance(value, type):
        return (
            type(value),
            tuple((f.name, norm(getattr(value, f.name))) for f in fields(value)),
        )
    if isinstance(value, list | tuple):
        return ("sequence", tuple(norm(v) for v in value))
    if isinstance(value, dict):
        return (
            "dict",
            frozenset((norm_key(k), norm(v)) for k, v in value.items()),
        )
    if isinstance(value, set | frozenset):
        return ("set", frozenset(norm(v) for v in value))
    if isinstance(value, Enum):
        return (type(value), value.value)
    return (type(value), value)


class CheckpointTest(IsolatedAsyncioTestCase):
    """멈춘 곳마다 상태를 create_serializer()로 저장하고 읽어도 같은 타입과 값이다."""

    def round_trip(self, value):
        serializer = create_serializer()
        # 허용 목록에 없는 타입을 읽으면 langgraph가 경고를 남긴다.
        with self.assertNoLogs("langgraph", "WARNING"):
            return serializer.loads_typed(serializer.dumps_typed(value))

    def assert_round_trips(self, result):
        """멈춘 곳의 상태 값과 질문(interrupt) 값이 모두 같은 타입과 값으로 돌아온다."""
        values = {k: v for k, v in result.items() if k != "__interrupt__"}
        question = result["__interrupt__"][0].value
        for name, value in [*values.items(), ("question", question)]:
            with self.subTest(key=name):
                restored = self.round_trip(value)
                self.assertEqual(norm(restored), norm(value))
        return values

    async def test_인원_확정에서_멈춘_상태(self):
        graph = create_graph(car_store())
        result = await graph.ainvoke({"request": request()}, config())
        values = self.assert_round_trips(result)
        self.assertEqual(set(values), {"request", "rules", "forecast"})

    async def test_입력_오류에서_멈춘_상태(self):
        graph = create_graph(plain_store())
        request_ = request(excluded_driver_ids=frozenset({"D404"}))
        await graph.ainvoke({"request": request_}, config())
        result = await graph.ainvoke(Command(resume=3), config())
        values = self.assert_round_trips(result)
        self.assertEqual(
            set(values),
            {
                "request",
                "rules",
                "forecast",
                "confirmed_headcount",
                "selection_request",
                "selection_handoff",
                "warnings",
            },
        )
        self.assertEqual(values["selection_handoff"].errors[0].ref, "D404")

    async def test_회사_차량_승인에서_멈춘_상태(self):
        graph = create_graph(car_store())
        await graph.ainvoke({"request": request(traffic=Traffic.CONGESTED)}, config())
        result = await graph.ainvoke(Command(resume=1), config())
        values = self.assert_round_trips(result)
        # 상태 정의의 키 중 입력 오류 답과 stale만 아직 없다 (새 키를 더하면 여기서 드러남)
        self.assertEqual(
            set(DispatchState.__annotations__) - set(values),
            {"review_decision", "stale"},
        )
        self.assertIs(type(values["rules"]), PlanningRules)
        self.assertIs(values["rules"].traffic, Traffic.CONGESTED)
        # 기준값은 읽은 뒤에도 같은 시간을 계산한다 (dict 키의 enum이 str로 돌아와도 조회됨)
        restored = self.round_trip(values["rules"])
        for leg, terminal in product(Leg, Terminal):
            self.assertEqual(
                restored.travel(leg, terminal), values["rules"].travel(leg, terminal)
            )
            self.assertEqual(
                restored.duration(leg, terminal),
                values["rules"].duration(leg, terminal),
            )

    async def test_멈춘_흐름을_다른_엔진이_이어받는다(self):
        saver = InMemorySaver(serde=create_serializer())
        store = car_store()
        await create_engine(store, saver=saver).run(request())
        # 같은 보관소를 읽는 새 엔진이 인원 확정부터 끝까지 이어 감
        other = create_engine(store, saver=saver)
        await other.resume("run-1", 1)
        done = await create_engine(store, saver=saver).resume("run-1", [A])
        self.assertEqual(done.plan.unassigned_keys, ())


class OneThreadTest(IsolatedAsyncioTestCase):
    async def test_한_run_id_안에서_세_단계가_이어진다(self):
        store = car_store()
        graph = create_graph(store)
        engine = LangGraphDispatchEngine(graph)
        await engine.run(request())
        await engine.resume("run-1", 1)

        # 같은 thread_id로 읽으면 세 단계의 결과가 모두 있다.
        state = await graph.aget_state(config())
        self.assertEqual(state.next, ("approve_company_car",))
        values = state.values
        self.assertIsNotNone(values["forecast"])  # 인원 예측
        self.assertEqual(values["confirmed_headcount"], 1)
        self.assertTrue(values["selection_handoff"].ok)  # 가능 기사 선별
        self.assertEqual([j.key for j in values["selection_handoff"].jobs], [OUT, A])
        self.assertIsNotNone(values["plan"])  # 배치 추천
        self.assertEqual(planned(values["plan"]), {OUT: "D1"})

    async def test_run_id가_다르면_상태가_섞이지_않는다(self):
        graph = create_graph(car_store())
        engine = LangGraphDispatchEngine(graph)
        await engine.run(request("run-1"))
        other = await graph.aget_state(config("run-2"))
        self.assertEqual(other.values, {})


class CallbacksTest(IsolatedAsyncioTestCase):
    async def test_콜백은_run_id마다_받아_실행에_넘긴다(self):
        seen = []

        class Recorder(BaseCallbackHandler):
            def __init__(self, run_id):
                self.run_id = run_id

            def on_chain_start(self, serialized, inputs, **kwargs):
                seen.append(self.run_id)

        engine = LangGraphDispatchEngine(
            create_graph(plain_store()), lambda run_id: [Recorder(run_id)]
        )
        await engine.run(request("run-1"))
        await engine.resume("run-1", 3)
        self.assertTrue(seen)
        self.assertEqual(set(seen), {"run-1"})

    async def test_콜백이_없어도_돈다(self):
        engine = LangGraphDispatchEngine(create_graph(plain_store()))
        progress = await engine.run(request())
        self.assertIs(progress.stage, DispatchStage.CONFIRM_HEADCOUNT)

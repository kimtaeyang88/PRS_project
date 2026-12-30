"""가능 기사 선별 LangGraph 노드 확인: 그래프를 실제로 compile하고 ainvoke로 실행한다.

저장소는 포트를 흉내 낸 가짜(in-memory)로 만든다. 날짜 2027-01-05(KST), 가맹점 CO1.

기본 규칙으로 손계산한 기준값 (같은 터미널 T1 간격 10분, 입고 T1은 약속 25분 전 출발·점유 50분,
출고 T1은 20분 전 출발·점유 40분):
  작업 J1 입고 T1 약속 10:00 → 점유 09:35~10:25
  작업 J2 출고 T1 약속 11:00 → 점유 10:40~11:20
  작업 J3 입고 T1 약속 14:00 → 점유 13:35~14:25
  근무: D1·D2 구간 05~19, D3 구간 13~19
  확정(다른 작업): D1 T1 09:00~09:30, D2 T1 11:20~12:00
  J1: D1 불가(09:30+10=09:40 > 출발 09:35), D2 가능(10:25+10=10:35 <= 11:20), D3 불가(출발 09:35가 13시 전) → (D2)
  J2: D1 가능(09:30+10=09:40 <= 10:40), D2 불가(11:20+10 > 11:20, 12:00+10 > 10:40), D3 불가 → (D1)
  J3: D1·D2·D3 모두 가능(확정 일정이 모두 한참 앞) → (D1, D2, D3)

로컬 더미 시나리오 실행은 test_langgraph_scenarios.py에서 확인한다.
"""

import asyncio
from datetime import date, datetime, timedelta, timezone
from unittest import TestCase

from langgraph.graph import END, START, StateGraph

from features.driver.application.selection.handoff import (
    IssueCode,
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.application.selection.select_service import run_selection
from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import ConfirmedAssignment, Driver
from features.driver.domain.enums import AssignmentStatus, Leg, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.selection.availability import Agent2Availability, WorkWindow
from features.driver.domain.service.selection import JobCandidates
from features.driver.infrastructure.langgraph.selection.graph import (
    SELECTION_NODE,
    build_selection_graph,
    make_selection_node,
)
from features.driver.infrastructure.langgraph.selection.state import SelectionGraphState

KST = timezone(timedelta(hours=9))
DAY = date(2027, 1, 5)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 5, hour, minute, tzinfo=KST)


class FakeDrivers:
    def __init__(self, availability, error=None):
        self._availability = availability
        self._error = error
        self.calls = []

    async def list_drivers(self, company_id):
        return [Driver("D1", "이름", "010-0000-0000")]

    async def add_drivers(self, company_id, drivers):
        raise NotImplementedError

    async def list_availability(self, company_id, work_date):
        self.calls.append((company_id, work_date))
        if self._error:
            raise self._error
        return list(self._availability)

    async def save_availability(self, company_id, work_date, availability):
        raise NotImplementedError


class FakeAssignments:
    def __init__(self, assignments):
        self._assignments = assignments
        self.calls = []

    async def list_by_date(self, company_id, work_date):
        self.calls.append((company_id, work_date))
        return list(self._assignments) if work_date == DAY else []

    async def save_all(self, company_id, work_date, assignments):
        raise NotImplementedError


class FakeJobs:
    def __init__(self, jobs):
        self._jobs = jobs
        self.calls = []

    async def list_jobs(self, company_id, work_date):
        self.calls.append((company_id, work_date))
        return list(self._jobs)


def assignment(assignment_id, driver_id, job_key, start, end):
    interval = BusyInterval(job_key, start, end)
    return Assignment(
        assignment_id,
        ConfirmedAssignment(driver_id, Terminal.T1, interval),
        "M1",
        AssignmentStatus.PENDING,
    )


def other(assignment_id, driver_id, start, end):
    """다른 작업(예약 OLD-<id>)의 확정 일정"""
    return assignment(
        assignment_id,
        driver_id,
        JobKey(f"OLD-{assignment_id}", Leg.RELEASE),
        start,
        end,
    )


def window(start_hour, end_hour):
    return (WorkWindow(at(start_hour), at(end_hour)),)


J1 = DriverJob("R1", Leg.INTAKE, Terminal.T1, at(10))
J2 = DriverJob("R2", Leg.RELEASE, Terminal.T1, at(11))
J3 = DriverJob("R3", Leg.INTAKE, Terminal.T1, at(14))

AVAILABILITY = [
    Agent2Availability("D1", True, work_windows=window(5, 19)),
    Agent2Availability("D2", True, work_windows=window(5, 19)),
    Agent2Availability("D3", True, work_windows=window(13, 19)),
]
SAVED = [
    other("A1", "D1", at(9, 0), at(9, 30)),
    other("A2", "D2", at(11, 20), at(12, 0)),
]


def stores(jobs=(J1, J2, J3), saved=SAVED, drivers_error=None):
    return (
        FakeDrivers(AVAILABILITY, drivers_error),
        FakeAssignments(saved),
        FakeJobs(jobs),
    )


def run_graph(state, graph_stores, rules=None):
    graph = build_selection_graph(*graph_stores, rules)
    return asyncio.run(graph.ainvoke(state))


def run_direct(request, graph_stores, rules=None):
    return asyncio.run(run_selection(request, *graph_stores, rules))


def request_state(**kwargs):
    return {"selection_request": SelectionRequest("CO1", DAY, **kwargs)}


class GraphOkTest(TestCase):
    def test_정상이면_손계산_후보를_넘김_데이터로_돌려준다(self):
        result = run_graph(request_state(), stores())

        handoff = result["selection_handoff"]
        self.assertIsInstance(handoff, SelectionHandoff)
        self.assertTrue(handoff.ok)
        self.assertEqual(
            handoff.candidates,
            (
                JobCandidates(J1.key, ("D2",)),
                JobCandidates(J2.key, ("D1",)),
                JobCandidates(J3.key, ("D1", "D2", "D3")),
            ),
        )
        self.assertEqual(handoff.available_count, 3)
        self.assertEqual(handoff.unassignable_keys, ())
        self.assertEqual((handoff.company_id, handoff.work_date), ("CO1", DAY))

    def test_같은_요청의_run_selection_결과와_같다(self):
        request = SelectionRequest("CO1", DAY, excluded_driver_ids=frozenset({"D1"}))
        graph_result = run_graph({"selection_request": request}, stores())
        direct = run_direct(request, stores())

        self.assertEqual(graph_result["selection_handoff"], direct)
        # D1 제외: J1 (D2) / J2 가능 기사 없음 / J3 (D2, D3)
        self.assertEqual(
            direct.candidates,
            (
                JobCandidates(J1.key, ("D2",)),
                JobCandidates(J2.key, ()),
                JobCandidates(J3.key, ("D2", "D3")),
            ),
        )

    def test_요청과_넘김_데이터가_결과_상태에_함께_남는다(self):
        state = request_state()
        result = run_graph(state, stores())

        self.assertEqual(set(result), {"selection_request", "selection_handoff"})
        self.assertEqual(result["selection_request"], state["selection_request"])

    def test_기준값을_그래프에_넘기면_선별에_반영된다(self):
        # 간격 60분: J1의 D2는 10:25+60=11:25 > 11:20이라 불가, D1도 불가 → 가능한 기사 없음
        result = run_graph(request_state(), stores(), PlanningRules(min_gap_minutes=60))

        handoff = result["selection_handoff"]
        self.assertEqual(handoff.candidates[0], JobCandidates(J1.key, ()))
        self.assertIn(J1.key, handoff.unassignable_keys)

    def test_그래프는_선별_노드_하나로_이어진다(self):
        graph = build_selection_graph(*stores())
        drawn = graph.get_graph()

        self.assertEqual(set(drawn.nodes), {START, SELECTION_NODE, END})
        self.assertEqual(
            {(e.source, e.target) for e in drawn.edges},
            {(START, SELECTION_NODE), (SELECTION_NODE, END)},
        )


class GraphInputErrorTest(TestCase):
    def test_입력_값_오류는_그래프를_끝까지_돌리고_errors에_코드가_담긴다(self):
        naive = DriverJob("R1", Leg.INTAKE, Terminal.T1, datetime(2027, 1, 5, 10))
        result = run_graph(request_state(), stores(jobs=(naive, J2)))

        handoff = result["selection_handoff"]
        self.assertFalse(handoff.ok)
        self.assertEqual([e.code for e in handoff.errors], [IssueCode.NAIVE_TIME])
        self.assertEqual(handoff.errors[0].ref, "R1:INTAKE")
        # 오류가 있으면 선별하지 않음
        self.assertEqual(handoff.candidates, ())
        self.assertEqual(handoff.available_count, 0)
        self.assertEqual(handoff.availability, ())

    def test_요청_형식_오류는_저장소를_조회하지_않고_INVALID_REQUEST를_돌려준다(self):
        graph_stores = stores()
        state = {"selection_request": SelectionRequest(" ", DAY)}
        result = run_graph(state, graph_stores)

        handoff = result["selection_handoff"]
        self.assertEqual([e.code for e in handoff.errors], [IssueCode.INVALID_REQUEST])
        self.assertEqual(handoff.errors[0].ref, "company_id")
        self.assertEqual(graph_stores[0].calls, [])

    def test_저장소_값_오류는_STORE_ERROR로_돌려준다(self):
        result = run_graph(
            request_state(), stores(drivers_error=ValueError("drivers.json 값 오류"))
        )

        handoff = result["selection_handoff"]
        self.assertEqual([e.code for e in handoff.errors], [IssueCode.STORE_ERROR])

    def test_저장소의_그_밖의_예외는_run_selection처럼_그래프_밖으로_나간다(self):
        with self.assertRaises(RuntimeError):
            run_graph(request_state(), stores(drivers_error=RuntimeError("연결 끊김")))
        with self.assertRaises(RuntimeError):
            run_direct(
                SelectionRequest("CO1", DAY),
                stores(drivers_error=RuntimeError("연결 끊김")),
            )


class GraphMissingRequestTest(TestCase):
    def assert_invalid_request(self, state, graph_stores):
        result = run_graph(state, graph_stores)

        handoff = result["selection_handoff"]
        self.assertFalse(handoff.ok)
        self.assertEqual([e.code for e in handoff.errors], [IssueCode.INVALID_REQUEST])
        self.assertEqual(handoff.errors[0].ref, "selection_request")
        self.assertEqual(handoff.candidates, ())
        # 요청이 없어 가맹점·근무일을 알 수 없으므로 빈 값으로 채움
        self.assertEqual((handoff.company_id, handoff.work_date), ("", date.min))
        # 저장소는 조회하지 않음
        self.assertEqual(graph_stores[0].calls, [])
        self.assertEqual(graph_stores[1].calls, [])
        self.assertEqual(graph_stores[2].calls, [])

    def test_요청_키가_없으면_INVALID_REQUEST를_돌려준다(self):
        self.assert_invalid_request({}, stores())

    def test_요청_값이_None이면_INVALID_REQUEST를_돌려준다(self):
        self.assert_invalid_request({"selection_request": None}, stores())

    def test_요청_타입이_다르면_INVALID_REQUEST를_돌려준다(self):
        for wrong in ({"company_id": "CO1", "work_date": DAY}, "CO1", 1):
            with self.subTest(wrong=wrong):
                self.assert_invalid_request({"selection_request": wrong}, stores())

    def test_오류_메시지에_받은_값을_넣지_않는다(self):
        secret = "010-1234-5678"
        result = run_graph({"selection_request": secret}, stores())

        self.assertNotIn(secret, result["selection_handoff"].errors[0].message)


class GraphReselectionTest(TestCase):
    def test_재선별_대상만_결과에_나온다(self):
        # 대상 J1·J2: 위 기준값의 J1 (D2), J2 (D1). J3은 나오지 않음
        result = run_graph(
            request_state(target_job_keys=frozenset({J2.key, J1.key})), stores()
        )

        handoff = result["selection_handoff"]
        self.assertTrue(handoff.ok)
        self.assertEqual(
            handoff.candidates,
            (JobCandidates(J1.key, ("D2",)), JobCandidates(J2.key, ("D1",))),
        )

    def test_대상_작업_자신의_배정은_빼고_다른_작업의_확정_일정은_쓴다(self):
        # D2가 J1을 09:35~10:25에 이미 맡고 있음 (대상 자신의 배정이라 판정에서 뺌)
        #   → J1: D1 불가(09:30+10=09:40 > 09:35, A1은 다른 작업이라 그대로 씀), D2 가능 → (D2)
        # 빼지 않으면 D2의 자기 배정과 겹쳐 후보가 없어짐
        saved = [*SAVED, assignment("A3", "D2", J1.key, at(9, 35), at(10, 25))]
        request = SelectionRequest("CO1", DAY, target_job_keys=frozenset({J1.key}))
        result = run_graph({"selection_request": request}, stores(saved=saved))

        self.assertEqual(
            result["selection_handoff"].candidates, (JobCandidates(J1.key, ("D2",)),)
        )
        self.assertEqual(
            result["selection_handoff"], run_direct(request, stores(saved=saved))
        )

    def test_그날_작업에_없는_대상은_UNKNOWN_TARGET_JOB이다(self):
        missing = JobKey("R9", Leg.INTAKE)
        result = run_graph(
            request_state(target_job_keys=frozenset({missing})), stores()
        )

        handoff = result["selection_handoff"]
        self.assertEqual(
            [e.code for e in handoff.errors], [IssueCode.UNKNOWN_TARGET_JOB]
        )
        self.assertEqual(handoff.errors[0].ref, "R9:INTAKE")


class WideState(SelectionGraphState):
    """다른 담당자의 키가 함께 있는 상태를 흉내 낸 확장 상태 (병합된 상태 모양)"""

    other_result: dict
    note: str


class GraphKeepOtherKeysTest(TestCase):
    def wide_graph(self):
        graph = StateGraph(WideState)
        graph.add_node(SELECTION_NODE, make_selection_node(*stores()))
        graph.add_edge(START, SELECTION_NODE)
        graph.add_edge(SELECTION_NODE, END)
        return graph.compile()

    def test_노드는_selection_handoff_키만_돌려준다(self):
        node = make_selection_node(*stores())
        update = asyncio.run(
            node({"selection_request": SelectionRequest("CO1", DAY), "note": "그대로"})
        )

        self.assertEqual(set(update), {"selection_handoff"})

    def test_다른_상태_키는_실행_뒤에도_그대로_남는다(self):
        other_result = {"ids": [1, 2]}
        result = asyncio.run(
            self.wide_graph().ainvoke(
                {**request_state(), "other_result": other_result, "note": "그대로"}
            )
        )

        self.assertEqual(result["other_result"], {"ids": [1, 2]})
        self.assertEqual(result["note"], "그대로")
        self.assertTrue(result["selection_handoff"].ok)

    def test_selection_handoff가_이미_있으면_새_결과로_바뀐다(self):
        old = SelectionHandoff("CO0", date(2020, 1, 1), available_count=99)
        result = asyncio.run(
            self.wide_graph().ainvoke({**request_state(), "selection_handoff": old})
        )

        self.assertEqual(result["selection_handoff"].company_id, "CO1")
        self.assertEqual(result["selection_handoff"].available_count, 3)

"""오류 경계 확인: 예외 전파, 개인정보 비노출, LangGraph 체크포인터 저장·복원.

날짜 2027-01-05(KST), 가맹점 CO1. 저장소는 포트를 흉내 낸 가짜 또는 임시 폴더의 JsonStore를 쓴다.

1. 예외 전파: 저장소의 ValueError / FileNotFoundError는 STORE_ERROR로, 그 밖의 예외(KeyError, RuntimeError 등)는
   저장소 4곳(근무표, 기사 명단, 배정, 작업) 어디서 나도 run_selection과 그래프 밖으로 그대로 나감
2. 개인정보: 기사 이름·전화번호 센티널을 담은 데이터로 모든 오류 경로를 일으켜도
   예외 메시지와 repr(넘김 데이터)에 센티널이 없음 (식별자 열 값은 메시지에 나올 수 있어 센티널을 넣지 않음)
3. 체크포인터: MemorySaver로 넘김 데이터를 저장·복원할 수 있음
   msgpack은 튜플을 구분하지 않아 복원하면 튜플 필드가 리스트가 됨 (내용은 같고 비교·해시만 다름)
"""

import asyncio
import dataclasses
import json
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import TestCase

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from features.driver.application.selection.handoff import (
    IssueCode,
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.application.selection.select_service import run_selection
from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import ConfirmedAssignment, Driver
from features.driver.domain.enums import AssignmentStatus, Leg, Shift, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.selection.availability import Agent2Availability, WorkWindow
from features.driver.infrastructure.json_store import JsonStore
from features.driver.infrastructure.langgraph.selection.graph import (
    SELECTION_NODE,
    build_selection_graph,
    make_selection_node,
)
from features.driver.infrastructure.langgraph.selection.state import SelectionGraphState
from tests.features.driver.infrastructure.test_json_store import (
    ASSIGNMENTS,
    AVAILABILITY,
    DRIVERS,
    JOBS,
)

KST = timezone(timedelta(hours=9))
DAY = date(2027, 1, 5)
NAME = "홍길동센티널"
PHONE = "010-9999-8888"


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 5, hour, minute, tzinfo=KST)


class Stores:
    """포트를 흉내 낸 가짜 저장소 한 벌. errors는 {호출 이름: 낼 예외}"""

    def __init__(self, errors=None, jobs=None, availability=None, confirmed=None):
        self.errors = errors or {}
        self.jobs = (
            [DriverJob("R1", Leg.INTAKE, Terminal.T1, at(10))] if jobs is None else jobs
        )
        self.availability = (
            [Agent2Availability("D1", True, work_windows=(WorkWindow(at(5), at(19)),))]
            if availability is None
            else availability
        )
        self.confirmed = [] if confirmed is None else confirmed

    def _maybe_raise(self, name):
        if name in self.errors:
            raise self.errors[name]

    # DriverRepository
    async def list_drivers(self, company_id):
        self._maybe_raise("roster")
        return [Driver("D1", NAME, PHONE), Driver("D2", NAME, PHONE)]

    async def add_drivers(self, company_id, drivers):
        raise NotImplementedError

    async def list_availability(self, company_id, work_date):
        self._maybe_raise("availability")
        return list(self.availability)

    async def save_availability(self, company_id, work_date, availability):
        raise NotImplementedError

    # AssignmentRepository
    async def list_by_date(self, company_id, work_date):
        self._maybe_raise("assignments")
        return list(self.confirmed) if work_date == DAY else []

    async def save_all(self, company_id, work_date, assignments):
        raise NotImplementedError

    # DriverJobRepository
    async def list_jobs(self, company_id, work_date):
        self._maybe_raise("jobs")
        return list(self.jobs)


def select(request, stores):
    return asyncio.run(run_selection(request, stores, stores, stores))


def invoke(request, stores):
    graph = build_selection_graph(stores, stores, stores)
    return asyncio.run(graph.ainvoke({"selection_request": request}))


# 제외 기사 D2는 근무표에 없어 기사 명단을 조회하게 하는 요청
ROSTER_REQUEST = SelectionRequest("CO1", DAY, excluded_driver_ids=frozenset({"D2"}))
REQUEST = SelectionRequest("CO1", DAY)


class ExceptionBoundaryTest(TestCase):
    # (저장소 호출 이름, 그 호출이 일어나는 요청)
    CALLS = (
        ("availability", REQUEST),
        ("roster", ROSTER_REQUEST),
        ("assignments", REQUEST),
        ("jobs", REQUEST),
    )

    def test_KeyError_RuntimeError는_어느_저장소에서_나도_그래프_밖으로_나간다(self):
        for name, request in self.CALLS:
            for error in (KeyError("D1"), RuntimeError("연결 끊김")):
                stores = Stores({name: error})
                with self.subTest(call=name, error=type(error).__name__):
                    with self.assertRaises(type(error)):
                        select(request, stores)
                    with self.assertRaises(type(error)):
                        invoke(request, stores)

    def test_ValueError_FileNotFoundError는_STORE_ERROR로_돌려주고_그래프도_끝까지_간다(
        self,
    ):
        for name, request in self.CALLS:
            for error in (ValueError("값 오류"), FileNotFoundError("파일 없음")):
                stores = Stores({name: error})
                with self.subTest(call=name, error=type(error).__name__):
                    direct = select(request, stores)
                    graphed = invoke(request, stores)["selection_handoff"]
                    for handoff in (direct, graphed):
                        self.assertEqual(
                            [e.code for e in handoff.errors], [IssueCode.STORE_ERROR]
                        )
                        self.assertEqual(handoff.errors[0].message, str(error))
                        self.assertEqual(handoff.candidates, ())


class SentinelStore:
    """센티널 전화번호·이름을 모든 행의 식별자가 아닌 열에 담은 JSON 폴더 한 벌"""

    IDENTIFIER_COLUMNS = ("id", "driver_id", "reservation_id", "company_id")

    @staticmethod
    def tables() -> dict[str, list[dict]]:
        tables = {
            "drivers.json": [dict(r) for r in DRIVERS],
            "driver_availability.json": [dict(r) for r in AVAILABILITY],
            "driver_jobs.json": [dict(r) for r in JOBS],
            "assignments.json": [dict(r) for r in ASSIGNMENTS],
        }
        for rows in tables.values():
            for row in rows:
                row["memo"] = f"{NAME} {PHONE}"
        for row in tables["drivers.json"]:
            row["name"], row["phone"] = NAME, PHONE
        return tables

    @staticmethod
    def write(folder: Path, tables: dict[str, object]) -> None:
        for name, rows in tables.items():
            (folder / name).write_text(json.dumps(rows), encoding="utf-8")


class PrivacyTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def assert_no_secret(self, text: str, label: str):
        for secret in (NAME, PHONE):
            self.assertNotIn(secret, text, label)

    def run_folder(self, label: str) -> int:
        """폴더로 선별을 돌려 오류 경로의 메시지를 확인하고, 확인한 오류 건수(0 또는 1)를 돌려줌"""
        try:
            store = JsonStore(self.folder)
        except (ValueError, FileNotFoundError) as error:
            self.assert_no_secret(str(error), label)
            return 1
        # 만들 때 걸리지 않은 값은 읽을 때 오류가 될 수 있으므로 서비스까지 돌림 (예외가 나가면 테스트 실패)
        handoff = asyncio.run(run_selection(REQUEST, store, store, store))
        self.assert_no_secret(repr(handoff), label)
        return int(not handoff.ok)

    def test_센티널이_담긴_올바른_폴더는_오류_없이_선별된다(self):
        SentinelStore.write(self.folder, SentinelStore.tables())
        store = JsonStore(self.folder)
        handoff = asyncio.run(run_selection(REQUEST, store, store, store))
        self.assertTrue(handoff.ok)
        self.assert_no_secret(repr(handoff), "올바른 폴더")

    def test_식별자가_아닌_열을_망가뜨려도_오류_메시지에_센티널이_없다(self):
        bad_values = (
            PHONE,
            [PHONE],
            {"phone": PHONE},
            [{"start": PHONE, "end": PHONE}],
            None,
        )
        checked = errors = 0
        for table, rows in SentinelStore.tables().items():
            for column in rows[0]:
                if column in SentinelStore.IDENTIFIER_COLUMNS:
                    continue
                for bad in bad_values:
                    tables = SentinelStore.tables()
                    tables[table][0][column] = bad
                    SentinelStore.write(self.folder, tables)
                    label = f"{table}.{column}={bad!r}"
                    with self.subTest(label):
                        errors += self.run_folder(label)
                        checked += 1
        # 망가뜨린 경우가 실제로 오류를 많이 만들었는지(센티널 검사가 비어 있지 않은지) 확인
        self.assertGreater(checked, 100)
        self.assertGreater(errors, 50)

    def test_파일이_없거나_형식이_틀려도_오류_메시지에_센티널이_없다(self):
        broken = {
            "JSON 아님": "{" + PHONE,
            "배열 아님": json.dumps({"phone": PHONE}),
            "행이 객체 아님": json.dumps([PHONE]),
        }
        for table in SentinelStore.tables():
            for kind, text in broken.items():
                SentinelStore.write(self.folder, SentinelStore.tables())
                (self.folder / table).write_text(text, encoding="utf-8")
                label = f"{table} {kind}"
                with self.subTest(label):
                    self.assertEqual(self.run_folder(label), 1, label)
            SentinelStore.write(self.folder, SentinelStore.tables())
            (self.folder / table).unlink()
            with self.subTest(f"{table} 없음"):
                if table == "assignments.json":  # 선택 파일
                    self.assertEqual(self.run_folder(table), 0)
                else:
                    self.assertEqual(self.run_folder(f"{table} 없음"), 1)

    def test_서비스의_모든_오류_코드_경로에서_넘김_데이터에_센티널이_없다(self):
        naive = datetime(2027, 1, 5, 10)
        interval = BusyInterval(
            JobKey("OLD", Leg.RELEASE), naive, naive + timedelta(hours=1)
        )
        naive_confirmed = Assignment(
            "A1",
            ConfirmedAssignment("D1", Terminal.T1, interval),
            "M1",
            AssignmentStatus.PENDING,
        )
        twin = [
            DriverJob("R1", Leg.INTAKE, Terminal.T1, at(10)),
            DriverJob("R1", Leg.INTAKE, Terminal.T2, at(11)),
        ]
        d1 = Agent2Availability("D1", True, work_windows=(WorkWindow(at(5), at(19)),))
        cases = {
            IssueCode.INVALID_REQUEST: (SelectionRequest(" CO1", DAY), Stores()),
            IssueCode.STORE_ERROR: (
                REQUEST,
                Stores({"jobs": ValueError("driver_jobs.json 값 오류")}),
            ),
            IssueCode.NAIVE_TIME: (
                REQUEST,
                Stores(jobs=[DriverJob("R1", Leg.INTAKE, Terminal.T1, naive)]),
            ),
            "NAIVE_TIME 확정": (REQUEST, Stores(confirmed=[naive_confirmed])),
            IssueCode.DUPLICATE_JOB: (REQUEST, Stores(jobs=twin)),
            IssueCode.DUPLICATE_AVAILABILITY: (REQUEST, Stores(availability=[d1, d1])),
            IssueCode.UNKNOWN_TARGET_JOB: (
                SelectionRequest(
                    "CO1", DAY, target_job_keys=frozenset({JobKey("R9", Leg.RELEASE)})
                ),
                Stores(),
            ),
            IssueCode.UNKNOWN_EXCLUDED_DRIVER: (
                SelectionRequest("CO1", DAY, excluded_driver_ids=frozenset({"D404"})),
                Stores(),
            ),
        }
        for label, (request, stores) in cases.items():
            with self.subTest(str(label)):
                for handoff in (
                    select(request, stores),
                    invoke(request, stores)["selection_handoff"],
                ):
                    self.assertFalse(handoff.ok, label)
                    self.assert_no_secret(repr(handoff), str(label))
                    if isinstance(label, IssueCode):
                        self.assertEqual([e.code for e in handoff.errors], [label])

    def test_요청이_없을_때의_오류_데이터에도_센티널이_없다(self):
        graph = build_selection_graph(Stores(), Stores(), Stores())
        for state in ({}, {"selection_request": PHONE}):
            with self.subTest(state=state):
                handoff = asyncio.run(graph.ainvoke(state))["selection_handoff"]
                self.assertEqual(
                    [e.code for e in handoff.errors], [IssueCode.INVALID_REQUEST]
                )
                self.assertNotIn(PHONE, repr(handoff))


def normalize(value):
    """리스트를 튜플로 되돌림 (msgpack는 튜플을 구분하지 않음)"""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return type(value)(
            **{
                f.name: normalize(getattr(value, f.name))
                for f in dataclasses.fields(value)
            }
        )
    if isinstance(value, list | tuple):
        return tuple(normalize(v) for v in value)
    return value


class CheckpointerTest(TestCase):
    """MemorySaver를 붙인 그래프가 요청과 넘김 데이터를 저장하고 같은 내용으로 복원하는지 확인"""

    def graph(self, stores):
        graph = StateGraph(SelectionGraphState)
        graph.add_node(SELECTION_NODE, make_selection_node(stores, stores, stores))
        graph.add_edge(START, SELECTION_NODE)
        graph.add_edge(SELECTION_NODE, END)
        return graph.compile(checkpointer=MemorySaver())

    def round_trip(self, request, stores):
        app = self.graph(stores)
        config = {"configurable": {"thread_id": "t1"}}
        result = asyncio.run(app.ainvoke({"selection_request": request}, config))
        snapshot = asyncio.run(app.aget_state(config))
        return result["selection_handoff"], snapshot.values

    def test_정상_결과를_저장하고_같은_내용으로_복원한다(self):
        request = SelectionRequest(
            "CO1", DAY, excluded_driver_ids=frozenset({"D1"}), target_job_keys=None
        )
        # D1 제외: 후보 없음, D2는 근무표에 없어도 명단에는 있음 → 오류 아님
        original, restored_state = self.round_trip(request, Stores())
        restored = restored_state["selection_handoff"]

        self.assertTrue(original.ok)
        self.assertIsInstance(restored, SelectionHandoff)
        self.assertEqual(restored_state["selection_request"], request)
        self.assertEqual(normalize(restored), original)
        # frozenset, date, StrEnum, 시간대 있는 datetime이 형식 그대로 복원됨
        self.assertIsInstance(restored.excluded_driver_ids, frozenset)
        self.assertEqual(restored.excluded_driver_ids, frozenset({"D1"}))
        self.assertIsInstance(restored.work_date, date)
        window = restored.availability[0].work_windows[0]
        self.assertEqual(window.start, at(5))
        self.assertEqual(window.start.utcoffset(), timedelta(hours=9))
        self.assertIsInstance(restored.availability[0], Agent2Availability)
        self.assertIs(restored.availability[0].shift, Shift.ALL_DAY)

    def test_후보가_있는_결과도_복원한다(self):
        original, state = self.round_trip(REQUEST, Stores())
        restored = state["selection_handoff"]

        self.assertEqual(original.candidates[0].driver_ids, ("D1",))
        self.assertEqual(normalize(restored), original)
        self.assertEqual(restored.candidates[0].job_key, JobKey("R1", Leg.INTAKE))
        self.assertIs(restored.candidates[0].job_key.leg, Leg.INTAKE)

    def test_입력_오류_결과도_복원한다(self):
        request = SelectionRequest("CO1", DAY, excluded_driver_ids=frozenset({"D404"}))
        original, state = self.round_trip(request, Stores())
        restored = state["selection_handoff"]

        self.assertFalse(original.ok)
        self.assertEqual(normalize(restored), original)
        self.assertIs(restored.errors[0].code, IssueCode.UNKNOWN_EXCLUDED_DRIVER)

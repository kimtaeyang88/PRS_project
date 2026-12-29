"""agent 2 LangGraph 그래프를 로컬 더미 시나리오(tests/fixtures/driver)로 실행해 확인한다.

경로: JsonStore + input.json -> build_agent2_graph().ainvoke -> agent2_handoff
후보·불가 작업·출근 인원을 expected.json의 손계산 기대값과 비교하고, run_selection 직접 호출 결과와도 같은지 본다.
tests/fixtures/driver 폴더는 커밋하지 않는 로컬 더미라서 폴더가 없으면(CI) 건너뛴다.
알려진 차이(known_gap)가 있는 시나리오는 쓰지 않는다.
"""

import asyncio
import json
from datetime import date
from pathlib import Path
from unittest import TestCase, skipUnless

from features.driver.agent_2.application.select_service import run_selection
from features.driver.agent_2.domain.entities import JobKey
from features.driver.agent_2.domain.handoff import (
    Agent2Handoff,
    Agent2Request,
    IssueCode,
)
from features.driver.agent_2.infrastructure.json_store import JsonStore
from features.driver.agent_2.infrastructure.langgraph.graph import build_agent2_graph

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "driver"

# 기본(S01), 근무 구간 기준(Q01), 구간 경계(E14), 자정을 넘는 구간과 전날 배정(E13b), 해제된 배정(E10)
# 제외 기사 시나리오(E01)는 명단에 없는 제외 id(D9)가 들어 있어 따로 확인한다
LOCAL_SCENARIOS = (
    "S01_basic",
    "Q01_work_hours",
    "E14_window_boundary",
    "E13b_cross_midnight_window",
    "E10_released_assignment",
)


def key_text(key: JobKey) -> str:
    return f"{key.reservation_id}:{key.leg}"


def read_request(folder: Path) -> Agent2Request:
    given = json.loads((folder / "input.json").read_text(encoding="utf-8"))
    return Agent2Request(
        given["company_id"],
        date.fromisoformat(given["work_date"]),
        frozenset(given["excluded_driver_ids"]),
    )


def run_graph(folder: Path, request: Agent2Request | None = None) -> Agent2Handoff:
    """폴더의 JsonStore로 그래프를 실행해 넘김 데이터를 돌려준다 (요청을 안 주면 input.json 요청)."""
    store = JsonStore(folder)
    graph = build_agent2_graph(store, store, store)
    state = {"agent2_request": request or read_request(folder)}
    return asyncio.run(graph.ainvoke(state))["agent2_handoff"]


@skipUnless(FIXTURES.is_dir(), "tests/fixtures/driver 폴더가 없어 건너뜀")
class LocalScenarioGraphTest(TestCase):
    def assert_matches_expected(self, folder: Path, handoff: Agent2Handoff):
        expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
        self.assertNotIn("known_gap", expected)

        self.assertTrue(handoff.ok, handoff.errors)
        self.assertEqual(
            [(key_text(c.job_key), list(c.driver_ids)) for c in handoff.candidates],
            list(expected["candidates"].items()),
        )
        self.assertEqual(
            [key_text(k) for k in handoff.unassignable_keys], expected["unassignable"]
        )
        self.assertEqual(handoff.available_count, expected["available_count"])

    def test_그래프_후보가_시나리오_기대값과_같다(self):
        for name in LOCAL_SCENARIOS:
            with self.subTest(name):
                folder = FIXTURES / name
                self.assertTrue(folder.is_dir(), f"{name} 폴더가 없습니다")

                self.assert_matches_expected(folder, run_graph(folder))

    def test_그래프_결과가_run_selection_직접_호출과_같다(self):
        for name in (*LOCAL_SCENARIOS, "E01_absent_excluded"):
            with self.subTest(name):
                folder = FIXTURES / name
                store = JsonStore(folder)
                direct = asyncio.run(
                    run_selection(read_request(folder), store, store, store)
                )

                self.assertEqual(run_graph(folder), direct)

    def test_명단에_없는_제외_기사는_오류로_돌려주고_빼면_기대값과_같다(self):
        # E01의 input.json은 제외 기사 D3와 기사 명단에 없는 D9를 함께 줌
        # run_selection은 명단·근무표에 없는 제외 id를 UNKNOWN_EXCLUDED_DRIVER로 거부하므로
        # D9가 있으면 선별하지 않고 오류만 돌려주고, D9를 빼면 expected.json 기대값과 같아야 함
        folder = FIXTURES / "E01_absent_excluded"
        request = read_request(folder)
        self.assertEqual(request.excluded_driver_ids, frozenset({"D3", "D9"}))

        rejected = run_graph(folder, request)
        self.assertEqual(
            [(e.code, e.ref) for e in rejected.errors],
            [(IssueCode.UNKNOWN_EXCLUDED_DRIVER, "D9")],
        )
        self.assertEqual(rejected.candidates, ())

        without_d9 = Agent2Request(
            request.company_id, request.work_date, frozenset({"D3"})
        )
        self.assert_matches_expected(folder, run_graph(folder, without_d9))

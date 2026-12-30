"""가능 기사 선별 LangGraph 그래프를 로컬 더미 시나리오(tests/fixtures/driver)로 실행해 확인한다.

경로: JsonStore + input.json -> build_selection_graph().ainvoke -> selection_handoff
후보·불가 작업·출근 인원을 expected.json의 손계산 기대값과 비교하고, run_selection 직접 호출 결과와도 같은지 본다.
tests/fixtures/driver 폴더는 커밋하지 않는 로컬 더미라서 폴더가 없으면(CI) 건너뛴다.
알려진 차이(known_gap)가 있는 시나리오는 쓰지 않는다.
"""

import asyncio
import json
from datetime import date
from pathlib import Path
from unittest import TestCase, skipUnless

from features.driver.application.selection.handoff import (
    IssueCode,
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.application.selection.select_service import run_selection
from features.driver.domain.job import JobKey
from features.driver.infrastructure.json_store import JsonStore
from features.driver.infrastructure.langgraph.selection.graph import (
    build_selection_graph,
)

FIXTURES = Path(__file__).resolve().parents[5] / "fixtures" / "driver"

# 기본(S01), 결근·제외 기사(E01), 근무 구간 기준(Q01), 구간 경계(E14), 자정을 넘는 배정(E13), 해제된 배정(E10)
# 명단에 없는 제외 id(D9) 시나리오(E01b)와 근무 구간이 기준 시간 밖인 시나리오(E13b)는 선별하지 않고 오류만 돌려주므로 따로 확인한다
LOCAL_SCENARIOS = (
    "S01_basic",
    "E01_absent_excluded",
    "Q01_work_hours",
    "E14_window_boundary",
    "E13_cross_midnight_prev_day",
    "E10_released_assignment",
)


def key_text(key: JobKey) -> str:
    return f"{key.reservation_id}:{key.leg}"


def read_request(folder: Path) -> SelectionRequest:
    given = json.loads((folder / "input.json").read_text(encoding="utf-8"))
    return SelectionRequest(
        given["company_id"],
        date.fromisoformat(given["work_date"]),
        frozenset(given["excluded_driver_ids"]),
    )


def run_graph(folder: Path) -> SelectionHandoff:
    """폴더의 JsonStore로 그래프를 실행해 넘김 데이터를 돌려준다 (input.json 요청)."""
    store = JsonStore(folder)
    graph = build_selection_graph(store, store, store)
    state = {"selection_request": read_request(folder)}
    return asyncio.run(graph.ainvoke(state))["selection_handoff"]


@skipUnless(FIXTURES.is_dir(), "tests/fixtures/driver 폴더가 없어 건너뜀")
class LocalScenarioGraphTest(TestCase):
    def assert_matches_expected(self, folder: Path, handoff: SelectionHandoff):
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
        for name in (
            *LOCAL_SCENARIOS,
            "E01b_unknown_excluded",
            "E13b_cross_midnight_window",
        ):
            with self.subTest(name):
                folder = FIXTURES / name
                store = JsonStore(folder)
                direct = asyncio.run(
                    run_selection(read_request(folder), store, store, store)
                )

                self.assertEqual(run_graph(folder), direct)

    def test_명단에_없는_제외_기사는_선별하지_않고_오류로_돌려준다(self):
        # E01b의 input.json은 기사 명단·근무표에 없는 제외 id D9만 줌
        # run_selection은 이를 UNKNOWN_EXCLUDED_DRIVER로 거부하므로 선별하지 않고 오류만 돌려줘야 함
        folder = FIXTURES / "E01b_unknown_excluded"
        self.assertEqual(read_request(folder).excluded_driver_ids, frozenset({"D9"}))

        rejected = run_graph(folder)
        self.assertEqual(
            [(e.code, e.ref) for e in rejected.errors],
            [(IssueCode.UNKNOWN_EXCLUDED_DRIVER, "D9")],
        )
        self.assertEqual(rejected.candidates, ())
        self.assertEqual(rejected.available_count, 0)

    def test_근무_구간이_기준_시간_밖이면_선별하지_않고_오류로_돌려준다(self):
        # E13b의 기사 D1·D2는 종일(05~19시)인데 근무 구간이 00:00~06:00
        folder = FIXTURES / "E13b_cross_midnight_window"

        rejected = run_graph(folder)
        self.assertEqual(
            [(e.code, e.ref) for e in rejected.errors],
            [
                (IssueCode.WINDOW_OUT_OF_SHIFT, "D1"),
                (IssueCode.WINDOW_OUT_OF_SHIFT, "D2"),
            ],
        )
        self.assertEqual(rejected.candidates, ())
        self.assertEqual(rejected.available_count, 0)

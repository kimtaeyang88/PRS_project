"""tests/fixtures/driver 시나리오 폴더를 JsonStore로 읽어 손계산 기대값과 select_candidates 결과를 비교한다.

경로: JsonStore + input.json -> load_selection_inputs -> select_candidates

expected.json에 "known_gap": "<사유>"가 있으면 알려진 차이로 보고 기대값과 달라야 통과한다.
"""

import asyncio
import json
from datetime import date
from pathlib import Path
from unittest import TestCase, skipUnless

from features.driver.agent_2.application.load_inputs import load_selection_inputs
from features.driver.agent_2.domain.entities import PlanningRules
from features.driver.agent_2.infrastructure.json_store import JsonStore
from features.driver.domain.service.selection import select_candidates

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "driver"

ERRORS = {"ValueError": ValueError, "FileNotFoundError": FileNotFoundError}


def key_text(key) -> str:
    return f"{key.reservation_id}:{key.leg}"


def compare(expected: dict, result) -> list[str]:
    """기대와 실제의 차이를 작업별 문장으로 모아 돌려준다 (같으면 빈 목록)."""
    diffs = []
    actual = [(key_text(c.job_key), list(c.driver_ids)) for c in result.candidates]
    wanted = list(expected["candidates"].items())

    actual_keys = [k for k, _ in actual]
    wanted_keys = [k for k, _ in wanted]
    if actual_keys != wanted_keys:
        diffs.append(f"작업 목록: 기대 {wanted_keys} / 실제 {actual_keys}")

    actual_by_key = {}
    for key, ids in actual:
        actual_by_key.setdefault(key, ids)
    for key, ids in wanted:
        got = actual_by_key.get(key)
        if got != ids:
            diffs.append(f"{key} 후보: 기대 {ids} / 실제 {got}")

    unassignable = [key_text(k) for k in result.unassignable_keys]
    if unassignable != expected["unassignable"]:
        diffs.append(
            f"불가 작업: 기대 {expected['unassignable']} / 실제 {unassignable}"
        )

    if result.available_count != expected["available_count"]:
        diffs.append(
            f"출근 기사 수: 기대 {expected['available_count']} / 실제 {result.available_count}"
        )
    return diffs


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def run_scenario(folder: Path):
    """폴더의 저장소와 input.json으로 선별 결과를 만든다."""
    store = JsonStore(folder)
    given = read_json(folder / "input.json")
    inputs = asyncio.run(
        load_selection_inputs(
            store,
            store,
            store,
            given["company_id"],
            date.fromisoformat(given["work_date"]),
            given["excluded_driver_ids"],
        )
    )
    return select_candidates(
        inputs.jobs,
        inputs.availability,
        PlanningRules(),
        inputs.confirmed,
        inputs.excluded_driver_ids,
    )


@skipUnless(FIXTURES.is_dir(), "tests/fixtures/driver 폴더가 없어 건너뜀")
class ScenarioTest(TestCase):
    def test_scenarios(self):
        for folder in sorted(p for p in FIXTURES.iterdir() if p.is_dir()):
            with self.subTest(folder.name):
                error_file = folder / "expect_error.txt"
                if error_file.exists():
                    error = ERRORS[error_file.read_text(encoding="utf-8").strip()]
                    with self.assertRaises(error):
                        run_scenario(folder)
                    continue

                expected_file = folder / "expected.json"
                self.assertTrue(expected_file.exists(), "expected.json 이 없습니다")
                expected = read_json(expected_file)
                diffs = compare(expected, run_scenario(folder))
                gap = expected.get("known_gap")
                if gap:
                    # 알려진 차이: 기대값과 달라야 통과, 같아지면 실패해서 알린다
                    self.assertTrue(
                        diffs,
                        f"{folder.name}: 알려진 차이({gap})가 사라졌습니다. "
                        "expected.json의 known_gap을 지우세요",
                    )
                    continue
                if diffs:
                    note = " (question)" if expected["question"] else ""
                    self.fail(f"{folder.name}{note}\n" + "\n".join(diffs))

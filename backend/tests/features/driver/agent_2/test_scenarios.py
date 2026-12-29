"""tests/fixtures/driver 시나리오 폴더를 실행해 손계산 기대값과 select_candidates 결과를 비교한다."""

from pathlib import Path
from unittest import TestCase, skipUnless

from features.driver.agent_2.domain.entities import PlanningRules
from features.driver.domain.service.selection import select_candidates

from .dummy_loader import load_scenario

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


@skipUnless(FIXTURES.is_dir(), "tests/fixtures/driver 폴더가 없어 건너뜀")
class ScenarioTest(TestCase):
    def test_scenarios(self):
        for folder in sorted(p for p in FIXTURES.iterdir() if p.is_dir()):
            with self.subTest(folder.name):
                error_file = folder / "expect_error.txt"
                if error_file.exists():
                    error = ERRORS[error_file.read_text(encoding="utf-8").strip()]
                    with self.assertRaises(error):
                        load_scenario(folder)
                    continue

                scenario = load_scenario(folder)
                self.assertIsNotNone(scenario.expected, "expected.json 이 없습니다")
                result = select_candidates(
                    scenario.jobs,
                    scenario.availability,
                    PlanningRules(),
                    scenario.confirmed,
                    scenario.excluded_driver_ids,
                )
                diffs = compare(scenario.expected, result)
                if diffs:
                    note = " (question)" if scenario.expected["question"] else ""
                    self.fail(f"{folder.name}{note}\n" + "\n".join(diffs))

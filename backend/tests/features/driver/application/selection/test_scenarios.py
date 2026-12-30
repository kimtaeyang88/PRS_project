"""tests/fixtures/driver 시나리오 폴더를 JsonStore로 읽어 손계산 기대값과 선별 서비스 결과를 비교한다.

경로: JsonStore + input.json -> run_selection(요청 검증·조회·입력 검증·선별) -> 넘김 데이터

expected.json에 "errors": [{"code": "<IssueCode>", "ref": "<식별자 또는 null>"}]가 있으면 오류 시나리오로 본다.
선별하지 않고 오류 (code, ref) 목록이 같은지, 후보·불가 작업·출근 인원이 비어 있는지 비교한다.
expect_error.txt는 JsonStore를 만드는 단계(파일·중복 행)에서 나는 예외 이름이다.
저장소 조회 단계의 ValueError·FileNotFoundError는 run_selection이 STORE_ERROR로 바꾸므로 errors로 기대한다.

expected.json에 "known_gap": {"reason": "<사유>", "keys": [...]}가 있으면 알려진 차이로 본다.
비교 항목은 작업 키별 후보("R01:INTAKE" 등), "unassignable", "available_count", "jobs"(작업 목록의 중복·누락)다.
keys에 있는 항목은 기대값과 달라야 하고(같아지면 실패), keys에 없는 항목은 기대값과 같아야 한다.
"""

import asyncio
import json
from datetime import date
from pathlib import Path
from unittest import TestCase, skipUnless

from features.driver.application.selection.handoff import (
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.application.selection.select_service import run_selection
from features.driver.infrastructure.json_store import JsonStore

FIXTURES = Path(__file__).resolve().parents[4] / "fixtures" / "driver"

ERRORS = {"ValueError": ValueError, "FileNotFoundError": FileNotFoundError}


def key_text(key) -> str:
    return f"{key.reservation_id}:{key.leg}"


def compare(expected: dict, result: SelectionHandoff) -> dict[str, str]:
    """기대와 실제의 차이를 비교 항목별 문장으로 모아 돌려준다 (같으면 빈 사전).

    항목 이름: 작업 키("R01:INTAKE"), "jobs"(작업 목록), "unassignable", "available_count"
    """
    diffs = {}
    actual = [(key_text(c.job_key), list(c.driver_ids)) for c in result.candidates]
    wanted = list(expected["candidates"].items())

    actual_keys = [k for k, _ in actual]
    wanted_keys = [k for k, _ in wanted]
    if actual_keys != wanted_keys:
        diffs["jobs"] = f"작업 목록: 기대 {wanted_keys} / 실제 {actual_keys}"

    actual_by_key = {}
    for key, ids in actual:
        actual_by_key.setdefault(key, ids)
    for key, ids in wanted:
        got = actual_by_key.get(key)
        if got != ids:
            diffs[key] = f"{key} 후보: 기대 {ids} / 실제 {got}"

    unassignable = [key_text(k) for k in result.unassignable_keys]
    if unassignable != expected["unassignable"]:
        diffs["unassignable"] = (
            f"불가 작업: 기대 {expected['unassignable']} / 실제 {unassignable}"
        )

    if result.available_count != expected["available_count"]:
        diffs["available_count"] = (
            f"출근 기사 수: 기대 {expected['available_count']} / 실제 {result.available_count}"
        )
    return diffs


def compare_errors(expected: dict, result: SelectionHandoff) -> list[str]:
    """오류 시나리오: 오류 (code, ref) 목록과 '선별하지 않음'을 확인해 어긋난 내용을 문장으로 돌려준다."""
    problems = []
    wanted = [(e["code"], e["ref"]) for e in expected["errors"]]
    actual = [(str(e.code), e.ref) for e in result.errors]
    if actual != wanted:
        problems.append(f"오류: 기대 {wanted} / 실제 {actual}")
    if result.candidates or result.unassignable_keys or result.available_count:
        problems.append("오류가 있는데 선별 결과가 비어 있지 않습니다")
    return problems


def check_known_gap(name: str, gap: dict, expected: dict, diffs: dict[str, str]):
    """알려진 차이: keys 항목은 달라야 하고, 나머지 항목은 같아야 한다. 어긋난 내용을 문장으로 돌려준다."""
    keys = set(gap["keys"])
    names = {"jobs", "unassignable", "available_count", *expected["candidates"]}
    problems = [f"알 수 없는 비교 항목: {k}" for k in sorted(keys - names)]
    problems += [
        f"{name}: 알려진 차이({gap['reason']})의 항목 {k}가 사라졌습니다. "
        "expected.json의 known_gap.keys에서 지우세요"
        for k in sorted(keys & names - set(diffs))
    ]
    problems += [
        f"{name}: 알려진 차이(keys)에 없는 항목이 달라졌습니다 — {diffs[k]}"
        for k in diffs
        if k not in keys
    ]
    return problems


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def run_scenario(folder: Path) -> SelectionHandoff:
    """폴더의 저장소와 input.json 요청으로 선별 서비스를 실행해 넘김 데이터를 만든다."""
    store = JsonStore(folder)
    given = read_json(folder / "input.json")
    request = SelectionRequest(
        given["company_id"],
        date.fromisoformat(given["work_date"]),
        frozenset(given["excluded_driver_ids"]),
    )
    return asyncio.run(run_selection(request, store, store, store))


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
                result = run_scenario(folder)
                if "errors" in expected:
                    problems = compare_errors(expected, result)
                    if problems:
                        self.fail(f"{folder.name}\n" + "\n".join(problems))
                    continue

                self.assertTrue(result.ok, f"{folder.name}: 입력 오류 {result.errors}")
                diffs = compare(expected, result)
                gap = expected.get("known_gap")
                if gap:
                    problems = check_known_gap(folder.name, gap, expected, diffs)
                    if problems:
                        self.fail("\n".join(problems))
                    continue
                if diffs:
                    note = " (question)" if expected["question"] else ""
                    self.fail(f"{folder.name}{note}\n" + "\n".join(diffs.values()))

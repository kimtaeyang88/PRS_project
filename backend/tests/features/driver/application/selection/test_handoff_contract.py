"""가능 기사 선별 → 배치 추천 넘김 계약: 저장소 → 입력 읽기 → 가능 기사 선별

JSON 저장소에서 읽은 하루치 입력으로 select_candidates를 돌려
① 입력 작업이 선별 결과에 정확히 한 번씩만 나오는지 ② 출근 인원 수 ③ 가능 기사가 근무 구간·확정 일정으로 정해지는지 확인한다.
배정 출발 시각이 근무 구간 안인지는 공통 배정 코드의 확인이라
test_common_recompute_gap.py에서 확인한다(같은 입력을 load_handoff_inputs로 읽는다).

날짜 2027-01-05(KST), 가맹점 CO1. 입고 T1은 약속 30분 전 출발(점유 50분), 출고 T1은 17분 전 출발(점유 47분),
같은 터미널 간격 10분, 비대면 입고 출발은 5분 간격으로 미룰 수 있다.
근무 판정은 출발부터 복귀까지가 근무 구간 하나 안에 모두 들어야 한다.
"""

import asyncio
import json
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path
from unittest import TestCase

from features.driver.application.selection.handoff import (
    IssueCode,
    SelectionRequest,
)
from features.driver.application.selection.load_inputs import load_selection_inputs
from features.driver.application.selection.select_service import run_selection
from features.driver.domain.enums import Leg
from features.driver.domain.job import JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.selection import select_candidates
from features.driver.infrastructure.json_store import JsonStore

DAY = date(2027, 1, 5)
D = "2027-01-05"


def t(hh_mm: str, day: str = D) -> str:
    return f"{day}T{hh_mm}:00+09:00"


def window(start: str, end: str) -> dict:
    return {"start": t(start), "end": t(end)}


def availability(driver_id, available, shift, *windows) -> dict:
    return {
        "driver_id": driver_id,
        "company_id": "CO1",
        "work_date": D,
        "available": available,
        "shift": shift,
        "work_windows": [window(*w) for w in windows],
    }


def job(reservation_id, leg, scheduled_at, handover="FACE_TO_FACE", **overrides):
    row = {
        "reservation_id": reservation_id,
        "company_id": "CO1",
        "work_date": D,
        "leg": leg,
        "terminal": "T1",
        "scheduled_at": t(scheduled_at),
        "handover": handover,
    }
    return row | overrides


def saved(assignment_id, driver_id, reservation_id, start, end, status):
    return {
        "id": assignment_id,
        "company_id": "CO1",
        "work_date": D,
        "driver_id": driver_id,
        "reservation_id": reservation_id,
        "leg": "INTAKE",
        "terminal": "T1",
        "start": t(start),
        "end": t(end),
        "status": status,
        "assigned_by": "M1",
    }


# D1 분할 근무, D2·D3 오후(구간 13~19시), D4 결근, D5 오전인데 구간 없음(shift의 기준 시간 05~12시), D6 근무표 행 없음
DRIVERS = [
    {"id": f"D{n}", "company_id": "CO1", "name": f"기사{n}", "phone": ""}
    for n in range(1, 7)
]
AVAILABILITY = [
    availability("D1", True, "ALL_DAY", ("05:00", "09:00"), ("13:00", "19:00")),
    availability("D2", True, "AFTERNOON", ("13:00", "19:00")),
    availability("D3", True, "AFTERNOON", ("13:00", "19:00")),
    availability("D4", False, "ALL_DAY", ("05:00", "19:00")),
    availability("D5", True, "MORNING"),
]
JOBS = [
    job("R1", "INTAKE", "08:25"),  # 출발 07:55, 복귀 08:45
    job("R2", "INTAKE", "12:40", "CONTACTLESS"),  # 출발 후보 12:10부터
    job("R3", "RELEASE", "14:00"),  # 출발 13:43, 복귀 14:30
    job("R4", "INTAKE", "04:55"),  # 출발 04:25
    # 입력 날짜·가맹점이 아닌 작업은 결과에 나오면 안 된다.
    job("R5", "INTAKE", "09:25", work_date="2027-01-06"),
    job("R9", "INTAKE", "09:25", company_id="CO2"),
]
ASSIGNMENTS = [
    # D3의 16:00~17:00 확정 일정은 남고, 해제된 D2의 13:00~14:00 일정은 빠진다.
    saved("S1", "D3", "OLD1", "16:00", "17:00", "PENDING"),
    saved("S2", "D2", "OLD2", "13:00", "14:00", "RELEASED"),
]

R1, R2, R3, R4 = (
    JobKey("R1", Leg.INTAKE),
    JobKey("R2", Leg.INTAKE),
    JobKey("R3", Leg.RELEASE),
    JobKey("R4", Leg.INTAKE),
)


def write_tables(folder: Path, jobs=JOBS, assignments=ASSIGNMENTS) -> JsonStore:
    """위 입력표를 folder에 JSON으로 쓰고 그 폴더를 읽는 저장소를 만든다."""
    tables = {
        "drivers.json": DRIVERS,
        "driver_availability.json": AVAILABILITY,
        "driver_jobs.json": jobs,
        "assignments.json": assignments,
    }
    for name, rows in tables.items():
        (folder / name).write_text(json.dumps(rows), encoding="utf-8")
    return JsonStore(folder)


def load_handoff_inputs(folder: Path):
    """위 입력표를 folder에 JSON으로 쓰고 가능 기사 선별 입력 읽기로 하루치 입력을 만든다."""
    store = write_tables(folder)
    return asyncio.run(load_selection_inputs(store, store, store, "CO1", DAY))


class HandoffContractTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rules = PlanningRules()
        self.inputs = load_handoff_inputs(Path(tmp.name))
        self.selected = select_candidates(
            self.inputs.jobs,
            self.inputs.availability,
            self.rules,
            self.inputs.confirmed,
            self.inputs.excluded_driver_ids,
        )

    def test_입력_작업이_결과에_정확히_한_번씩_나온다(self):
        wanted = [R1, R2, R3, R4]
        self.assertEqual([j.key for j in self.inputs.jobs], wanted)
        # 선별 결과: 작업마다 후보 목록이 하나씩
        self.assertEqual([c.job_key for c in self.selected.candidates], wanted)
        # 같은 작업이 두 번 나오지 않고, 입력 날짜·가맹점이 아닌 R5·R9는 없다.
        self.assertEqual(
            Counter(c.job_key for c in self.selected.candidates), Counter(wanted)
        )

    def test_출근_인원_수는_출근_가능한_기사를_모두_센다(self):
        # D1·D2·D3·D5를 센다 (D4 결근, D6 근무표 행 없음). 구간이 없는 D5도 shift의 기준 시간으로 일한다.
        self.assertEqual(self.selected.available_count, 4)
        self.assertEqual(
            [d.driver_id for d in self.inputs.availability if d.available],
            ["D1", "D2", "D3", "D5"],
        )

    def test_가능_기사는_근무_구간과_확정_일정으로_정해진다(self):
        got = {c.job_key: c.driver_ids for c in self.selected.candidates}
        self.assertEqual(
            got,
            {
                # 07:55~08:45는 D1의 오전 구간과 D5의 기준 시간(05~12시)에 든다
                R1: ("D1", "D5"),
                R2: ("D1", "D2", "D3"),  # 13:00 출발이 세 명의 오후 구간에 든다
                R3: (
                    "D1",
                    "D2",
                    "D3",
                ),  # 13:43 출발, 해제된 D2 일정은 무시, D3 16:00까지 여유
                R4: (),  # 출발 04:25는 어느 구간에도 안 든다
            },
        )


# 확정 일정 비교용: 기사와 작업 키로만 본다.
def pairs(confirmed) -> set[tuple[str, JobKey]]:
    return {(c.driver_id, c.interval.job_key) for c in confirmed}


# 위 ASSIGNMENTS(S1 활성, S2 해제)에 선별 대상 작업의 배정을 더한다.
#   S3: D1의 R1(입고) 07:55~08:45, S4: D3의 R3(출고) 13:43~14:30 (둘 다 활성)
S3 = saved("S3", "D1", "R1", "07:55", "08:45", "PENDING")
S4 = saved("S4", "D3", "R3", "13:43", "14:30", "PENDING") | {"leg": "RELEASE"}
S1_PAIR = ("D3", JobKey("OLD1", Leg.INTAKE))
S3_PAIR = ("D1", R1)
S4_PAIR = ("D3", R3)


class SelectionHandoffJobsConfirmedTest(TestCase):
    def run_with(self, request, jobs=JOBS, assignments=ASSIGNMENTS):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = write_tables(Path(tmp.name), jobs, assignments)
        return asyncio.run(run_selection(request, store, store, store))

    def test_작업_키_집합은_후보_키_집합과_같다(self):
        for targets in (None, frozenset({R2, R4}), frozenset({R3})):
            with self.subTest(targets=targets):
                handoff = self.run_with(
                    SelectionRequest("CO1", DAY, target_job_keys=targets)
                )
                self.assertTrue(handoff.ok)
                job_keys = [j.key for j in handoff.jobs]
                self.assertEqual(set(job_keys), {c.job_key for c in handoff.candidates})
                # 같은 작업이 두 번 나오지 않는다.
                self.assertEqual(len(job_keys), len(set(job_keys)))
                expected = {R1, R2, R3, R4} if targets is None else set(targets)
                self.assertEqual(set(job_keys), expected)

    def test_가능_기사가_0명인_작업도_작업과_후보에_있다(self):
        handoff = self.run_with(SelectionRequest("CO1", DAY))
        # R4는 출발 04:25라 어느 근무 구간에도 안 든다.
        self.assertIn(R4, handoff.unassignable_keys)
        self.assertIn(R4, [j.key for j in handoff.jobs])
        self.assertEqual({c.job_key: c.driver_ids for c in handoff.candidates}[R4], ())

    def test_작업은_입력_날짜와_가맹점의_작업만_담는다(self):
        handoff = self.run_with(SelectionRequest("CO1", DAY))
        # R5(다른 날짜)와 R9(다른 가맹점)는 없다.
        self.assertEqual([j.key for j in handoff.jobs], [R1, R2, R3, R4])

    def test_확정_일정은_해제되지_않은_배정이다(self):
        handoff = self.run_with(SelectionRequest("CO1", DAY))
        # S1만 남는다 (S2는 해제)
        self.assertEqual(pairs(handoff.confirmed), {S1_PAIR})

    def test_전체_선별은_작업_자신의_배정을_뺀다(self):
        handoff = self.run_with(
            SelectionRequest("CO1", DAY), assignments=[*ASSIGNMENTS, S3, S4]
        )
        # R1·R3 자신의 배정(S3·S4)은 빠지고 S1만 남는다.
        self.assertEqual(pairs(handoff.confirmed), {S1_PAIR})

    def test_재선별은_대상_작업의_배정만_빼고_다른_작업의_배정은_남긴다(self):
        assignments = [*ASSIGNMENTS, S3, S4]
        cases = {
            frozenset({R1}): {S1_PAIR, S4_PAIR},  # R1의 S3만 빠짐
            frozenset({R3}): {S1_PAIR, S3_PAIR},  # R3의 S4만 빠짐
            frozenset({R2}): {S1_PAIR, S3_PAIR, S4_PAIR},  # 배정 없는 작업 → 모두 남음
        }
        for targets, expected in cases.items():
            with self.subTest(targets=targets):
                handoff = self.run_with(
                    SelectionRequest("CO1", DAY, target_job_keys=targets),
                    assignments=assignments,
                )
                self.assertEqual(pairs(handoff.confirmed), expected)

    def test_오류_결과는_작업과_확정_일정이_비어_있다(self):
        # 오프셋 없는 약속 시각은 저장소가 읽지 못해 STORE_ERROR로 돌아온다.
        naive = [job("R1", "INTAKE", "08:25") | {"scheduled_at": "2027-01-05T08:25:00"}]
        cases = {
            IssueCode.INVALID_REQUEST: self.run_with(SelectionRequest(" CO1", DAY)),
            IssueCode.STORE_ERROR: self.run_with(
                SelectionRequest("CO1", DAY), jobs=naive, assignments=[*ASSIGNMENTS, S3]
            ),
            IssueCode.UNKNOWN_TARGET_JOB: self.run_with(
                SelectionRequest(
                    "CO1", DAY, target_job_keys=frozenset({JobKey("R404", Leg.INTAKE)})
                ),
                assignments=[*ASSIGNMENTS, S3],
            ),
        }
        for code, handoff in cases.items():
            with self.subTest(code=code):
                self.assertEqual([e.code for e in handoff.errors], [code])
                self.assertEqual(handoff.jobs, ())
                self.assertEqual(handoff.confirmed, ())


class SelectionHandoffAvailabilityTest(TestCase):
    def run_with(self, request):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = write_tables(Path(tmp.name))
        return store, asyncio.run(run_selection(request, store, store, store))

    def test_성공하면_근무표의_기사_집합이_입력_근무표와_같다(self):
        for request in (
            SelectionRequest("CO1", DAY),
            SelectionRequest("CO1", DAY, target_job_keys=frozenset({R2})),
            SelectionRequest("CO1", DAY, excluded_driver_ids=frozenset({"D1"})),
        ):
            with self.subTest(request=request):
                store, handoff = self.run_with(request)
                self.assertTrue(handoff.ok)
                saved = asyncio.run(store.list_availability("CO1", DAY))
                self.assertEqual(
                    {a.driver_id for a in handoff.availability},
                    {a.driver_id for a in saved},
                )
                # 같은 기사가 두 번 나오지 않는다.
                self.assertEqual(
                    len(handoff.availability), len({a.driver_id for a in saved})
                )

    def test_오류_결과의_근무표는_비어_있다(self):
        _, handoff = self.run_with(SelectionRequest(" CO1", DAY))
        self.assertFalse(handoff.ok)
        self.assertEqual(handoff.availability, ())

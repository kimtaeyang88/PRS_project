"""agent 2 → agent 3 넘김 계약: 저장소 → 입력 읽기 → 가능 기사 선별

JSON 저장소에서 읽은 하루치 입력으로 select_candidates를 돌려
① 입력 작업이 선별 결과에 정확히 한 번씩만 나오는지 ② 출근 인원 수 ③ 가능 기사가 근무 구간·확정 일정으로 정해지는지 확인한다.
배정 출발 시각이 근무 구간 안인지는 공통 배정 코드가 근무 구간을 받아야 하므로
test_common_recompute_gap.py에서 알려진 차이로 확인한다(같은 입력을 load_handoff_inputs로 읽는다).

날짜 2027-01-05(KST), 가맹점 CO1. 입고 T1은 약속 25분 전 출발(점유 50분), 출고 T1은 20분 전 출발(점유 40분),
같은 터미널 간격 10분, 비대면 입고 출발은 5분 간격으로 미룰 수 있다.
"""

import asyncio
import json
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path
from unittest import TestCase

from features.driver.application.selection.load_inputs import load_selection_inputs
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


# D1 분할 근무, D2는 shift가 오전인데 구간은 오후, D3 오후, D4 결근, D5 출근인데 구간 없음, D6 근무표 행 없음
DRIVERS = [
    {"id": f"D{n}", "company_id": "CO1", "name": f"기사{n}", "phone": ""}
    for n in range(1, 7)
]
AVAILABILITY = [
    availability("D1", True, "ALL_DAY", ("05:00", "09:00"), ("13:00", "19:00")),
    availability("D2", True, "MORNING", ("13:00", "19:00")),
    availability("D3", True, "AFTERNOON", ("13:00", "19:00")),
    availability("D4", False, "ALL_DAY", ("05:00", "19:00")),
    availability("D5", True, "ALL_DAY"),
]
JOBS = [
    job("R1", "INTAKE", "08:25"),  # 출발 08:00
    job("R2", "INTAKE", "12:40", "CONTACTLESS"),  # 출발 후보 12:15부터
    job("R3", "RELEASE", "14:00"),  # 출발 13:40
    job("R4", "INTAKE", "04:55"),  # 출발 04:30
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


def load_handoff_inputs(folder: Path):
    """위 입력표를 folder에 JSON으로 쓰고 agent 2 입력 읽기로 하루치 입력을 만든다."""
    tables = {
        "drivers.json": DRIVERS,
        "driver_availability.json": AVAILABILITY,
        "driver_jobs.json": JOBS,
        "assignments.json": ASSIGNMENTS,
    }
    for name, rows in tables.items():
        (folder / name).write_text(json.dumps(rows), encoding="utf-8")
    store = JsonStore(folder)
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

    def test_출근_인원_수는_근무_구간이_있는_출근_기사만_센다(self):
        # D1·D2·D3만 센다 (D4 결근, D5 구간 없음은 결근으로 처리, D6 근무표 행 없음)
        self.assertEqual(self.selected.available_count, 3)
        self.assertEqual(
            [d.driver_id for d in self.inputs.availability if d.available],
            ["D1", "D2", "D3"],
        )

    def test_가능_기사는_근무_구간과_확정_일정으로_정해진다(self):
        got = {c.job_key: c.driver_ids for c in self.selected.candidates}
        self.assertEqual(
            got,
            {
                R1: ("D1",),  # 출발 08:00은 D1의 오전 구간뿐
                R2: ("D1", "D2", "D3"),  # 13:00 출발이 세 명의 오후 구간에 든다
                R3: (
                    "D1",
                    "D2",
                    "D3",
                ),  # 13:40 출발, 해제된 D2 일정은 무시, D3 16:00까지 여유
                R4: (),  # 출발 04:30은 어느 구간에도 안 든다
            },
        )

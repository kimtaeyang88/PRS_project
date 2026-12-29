"""agent 2 → agent 3 넘김 계약: 저장소 → 입력 읽기 → 가능 기사 선별 → 배치 추천

JSON 저장소에서 읽은 하루치 입력으로 select_candidates와 recommend_assignments를 이어서 돌려
① 입력 작업이 결과에 정확히 한 번씩만 나오는지 ② 출근 인원 수 ③ 배정 출발 시각이 기사 근무 구간 안인지 확인한다.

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

from features.driver.agent_2.application.load_inputs import load_selection_inputs
from features.driver.agent_2.domain.entities import JobKey, Leg, PlanningRules
from features.driver.agent_2.infrastructure.json_store import JsonStore
from features.driver.domain.service.assignment import recommend_assignments
from features.driver.domain.service.selection import select_candidates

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


def start_text(r) -> tuple:
    return (
        r.assignment.interval.job_key.reservation_id,
        r.assignment.driver_id,
        r.assignment.interval.start.strftime("%H:%M"),
    )


class HandoffContractTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        tables = {
            "drivers.json": DRIVERS,
            "driver_availability.json": AVAILABILITY,
            "driver_jobs.json": JOBS,
            "assignments.json": ASSIGNMENTS,
        }
        for name, rows in tables.items():
            (folder / name).write_text(json.dumps(rows), encoding="utf-8")

        store = JsonStore(folder)
        self.rules = PlanningRules()
        self.inputs = asyncio.run(
            load_selection_inputs(store, store, store, "CO1", DAY)
        )
        self.selected = select_candidates(
            self.inputs.jobs,
            self.inputs.availability,
            self.rules,
            self.inputs.confirmed,
            self.inputs.excluded_driver_ids,
        )
        self.plan = recommend_assignments(
            self.inputs.jobs,
            self.selected.candidates,
            self.inputs.availability,
            self.rules,
            self.inputs.confirmed,
        )

    def test_입력_작업이_결과에_정확히_한_번씩_나온다(self):
        wanted = [R1, R2, R3, R4]
        self.assertEqual([j.key for j in self.inputs.jobs], wanted)
        # 선별 결과: 작업마다 후보 목록이 하나씩
        self.assertEqual([c.job_key for c in self.selected.candidates], wanted)
        # 추천 결과: 추천된 작업과 추천하지 못한 작업이 겹치지 않고 모두 한 번씩
        placed = [r.assignment.interval.job_key for r in self.plan.recommendations]
        counts = Counter([*placed, *self.plan.unassigned_keys])
        self.assertEqual(counts, Counter(wanted))
        self.assertEqual(self.plan.unassigned_keys, (R4,))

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

    def test_배정_출발_시각이_모두_기사_근무_구간_안이다(self):
        # 손계산: 배정 순서는 후보 수가 적은 R4(0명) → R1(1명) → R3(3명) → 비대면 R2
        # R1 D1 08:00 / R3 D2(배정 0건이 D2뿐) 13:40
        # R2 첫 구간 안 후보는 13:00: D1 여유 4시간10분(R1 08:50 종료), D2 10분(R3 14:20 종료 뒤 14:30),
        #   D3 2시간10분(16:00 확정) → 배정 수가 모두 1건이라 여유가 가장 긴 D1
        self.assertEqual(
            [start_text(r) for r in self.plan.recommendations],
            [("R1", "D1", "08:00"), ("R2", "D1", "13:00"), ("R3", "D2", "13:40")],
        )
        windows = {d.driver_id: d.work_windows for d in self.inputs.availability}
        for r in self.plan.recommendations:
            start = r.assignment.interval.start
            with self.subTest(job=r.assignment.interval.job_key):
                self.assertTrue(
                    any(
                        w.start <= start < w.end
                        for w in windows[r.assignment.driver_id]
                    )
                )

import json
import tempfile
from pathlib import Path
from unittest import TestCase

from features.driver.agent_2.infrastructure.json_store import JsonStore

PHONE = "010-1234-5678"
DRIVERS = [
    {"id": "D1", "company_id": "CO1", "name": "기사1", "phone": PHONE},
    {"id": "D1", "company_id": "CO2", "name": "기사1", "phone": PHONE},
]


def availability(driver_id="D1", company_id="CO1", work_date="2027-01-05", **extra):
    day = work_date
    return {
        "driver_id": driver_id,
        "company_id": company_id,
        "work_date": day,
        "available": True,
        "shift": "ALL_DAY",
        "work_windows": [
            {"start": f"{day}T05:00:00+09:00", "end": f"{day}T19:00:00+09:00"}
        ],
    } | extra


def job(
    reservation_id="R1",
    leg="INTAKE",
    company_id="CO1",
    work_date="2027-01-05",
    **extra,
):
    return {
        "reservation_id": reservation_id,
        "company_id": company_id,
        "work_date": work_date,
        "leg": leg,
        "terminal": "T1",
        "scheduled_at": f"{work_date}T09:00:00+09:00",
        "handover": "FACE_TO_FACE",
    } | extra


class DuplicateRowTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def store(self, availability_rows, job_rows):
        tables = {
            "drivers.json": DRIVERS,
            "driver_availability.json": availability_rows,
            "driver_jobs.json": job_rows,
        }
        for name, rows in tables.items():
            (self.dir / name).write_text(json.dumps(rows), encoding="utf-8")
        return JsonStore(self.dir)

    def test_같은_작업이_두_번_있으면_거부한다(self):
        with self.assertRaises(ValueError) as caught:
            self.store([availability()], [job(), job()])
        message = str(caught.exception)
        for part in ("driver_jobs.json", "reservation_id", "R1", "INTAKE"):
            self.assertIn(part, message)

    def test_중복_작업은_나머지_값이_달라도_거부한다(self):
        # 시각이 다른 같은 (가맹점, 근무일, 예약, 입고/출고) 행도 같은 작업이다.
        late = job(scheduled_at="2027-01-05T11:00:00+09:00")
        with self.assertRaises(ValueError):
            self.store([availability()], [job(), late])

    def test_같은_작업은_다른_행_사이에_떨어져_있어도_거부한다(self):
        rows = [job(), job("R2"), job("R3", "RELEASE"), job()]
        with self.assertRaises(ValueError):
            self.store([availability()], rows)

    def test_키가_하나라도_다르면_다른_작업이다(self):
        rows = [
            job("R1", "INTAKE"),
            job("R1", "RELEASE"),  # 같은 예약의 출고
            job("R1", "INTAKE", work_date="2027-01-06"),  # 다른 근무일
            job("R1", "INTAKE", company_id="CO2"),  # 다른 가맹점
        ]
        store = self.store([availability()], rows)
        self.assertIsNotNone(store)

    def test_같은_기사_근무표가_두_번_있으면_거부한다(self):
        with self.assertRaises(ValueError) as caught:
            self.store([availability(), availability()], [job()])
        message = str(caught.exception)
        for part in ("driver_availability.json", "driver_id=D1"):
            self.assertIn(part, message)

    def test_중복_근무표는_나머지_값이_달라도_거부한다(self):
        absent = availability(available=False)
        with self.assertRaises(ValueError):
            self.store([availability(), absent], [job()])

    def test_근무일이나_가맹점이_다르면_다른_근무표다(self):
        rows = [
            availability(),
            availability(work_date="2027-01-06"),  # 같은 기사의 다른 근무일
            availability(company_id="CO2"),  # 다른 가맹점의 같은 번호 기사
        ]
        self.assertIsNotNone(self.store(rows, [job()]))

    def test_오류_메시지에는_이름이나_전화번호를_담지_않는다(self):
        cases = {
            "작업": ([availability()], [job(), job()]),
            "근무표": ([availability(), availability()], [job()]),
        }
        for name, (availability_rows, job_rows) in cases.items():
            with self.subTest(name), self.assertRaises(ValueError) as caught:
                self.store(availability_rows, job_rows)
            message = str(caught.exception)
            for secret in (PHONE, "기사1"):
                self.assertNotIn(secret, message)

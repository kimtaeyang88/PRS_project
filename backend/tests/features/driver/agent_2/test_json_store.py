import asyncio
import json
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from unittest import TestCase

from features.driver.agent_2.domain.entities import (
    Agent2Availability,
    Assignment,
    AssignmentStatus,
    BusyInterval,
    ConfirmedAssignment,
    Driver,
    DriverAvailability,
    DriverJob,
    Handover,
    JobKey,
    Leg,
    Shift,
    Terminal,
)
from features.driver.agent_2.infrastructure.json_store import JsonStore
from features.driver.domain.assignment import AssignmentConflict

KST = timezone(timedelta(hours=9))
DAY = date(2027, 1, 5)
OTHER_DAY = date(2027, 1, 6)

DRIVERS = [
    {"id": "D1", "company_id": "CO1", "name": "기사1", "phone": "010-1"},
    {"id": "D2", "company_id": "CO1", "name": "기사2", "phone": ""},
    {"id": "D9", "company_id": "CO2", "name": "기사9", "phone": "010-9"},
]
AVAILABILITY = [
    {
        "driver_id": "D1",
        "company_id": "CO1",
        "work_date": "2027-01-05",
        "available": True,
        "shift": "MORNING",
        "work_start": "05:00",
        "work_end": "11:00",
    },
    {
        "driver_id": "D2",
        "company_id": "CO1",
        "work_date": "2027-01-05",
        "available": False,
        "shift": "ALL_DAY",
        "work_start": "05:00",
        "work_end": "19:00",
    },
    {
        "driver_id": "D3",
        "company_id": "CO1",
        "work_date": "2027-01-06",
        "available": True,
        "shift": "ALL_DAY",
        "work_start": "05:00",
        "work_end": "19:00",
    },
    {
        "driver_id": "D9",
        "company_id": "CO2",
        "work_date": "2027-01-05",
        "available": True,
        "shift": "ALL_DAY",
        "work_start": "05:00",
        "work_end": "19:00",
    },
]
JOBS = [
    {
        "reservation_id": "R1",
        "company_id": "CO1",
        "work_date": "2027-01-05",
        "leg": "INTAKE",
        "terminal": "T1",
        "scheduled_at": "2027-01-05T09:00:00+09:00",
        "handover": "FACE_TO_FACE",
    },
    {
        "reservation_id": "R2",
        "company_id": "CO1",
        "work_date": "2027-01-05",
        "leg": "RELEASE",
        "terminal": "T2",
        "scheduled_at": "2027-01-05T10:00:00+09:00",
        "handover": "CONTACTLESS",
    },
    {
        "reservation_id": "R3",
        "company_id": "CO1",
        "work_date": "2027-01-06",
        "leg": "INTAKE",
        "terminal": "T1",
        "scheduled_at": "2027-01-06T09:00:00+09:00",
        "handover": "FACE_TO_FACE",
    },
    {
        "reservation_id": "R9",
        "company_id": "CO2",
        "work_date": "2027-01-05",
        "leg": "INTAKE",
        "terminal": "T1",
        "scheduled_at": "2027-01-05T09:00:00+09:00",
        "handover": "FACE_TO_FACE",
    },
]
ASSIGNMENTS = [
    {
        "id": "A1",
        "company_id": "CO1",
        "work_date": "2027-01-05",
        "driver_id": "D1",
        "reservation_id": "OLD",
        "leg": "RELEASE",
        "terminal": "T1",
        "start": "2027-01-05T07:00:00+09:00",
        "end": "2027-01-05T08:00:00+09:00",
        "status": "COMPLETED",
        "assigned_by": "M1",
    },
    {
        "id": "A2",
        "company_id": "CO1",
        "work_date": "2027-01-06",
        "driver_id": "D1",
        "reservation_id": "NEXT",
        "leg": "INTAKE",
        "terminal": "T1",
        "start": "2027-01-06T07:00:00+09:00",
        "end": "2027-01-06T08:00:00+09:00",
        "status": "PENDING",
        "assigned_by": "M1",
    },
    {
        "id": "A9",
        "company_id": "CO2",
        "work_date": "2027-01-05",
        "driver_id": "D9",
        "reservation_id": "OTHER",
        "leg": "INTAKE",
        "terminal": "T1",
        "start": "2027-01-05T07:00:00+09:00",
        "end": "2027-01-05T08:00:00+09:00",
        "status": "PENDING",
        "assigned_by": "M9",
    },
]

REQUIRED_FILES = ("drivers.json", "driver_availability.json", "driver_jobs.json")


def run(coro):
    return asyncio.run(coro)


def at(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KST)


def assignment(
    assignment_id: str,
    reservation_id: str,
    leg: Leg = Leg.INTAKE,
    status: AssignmentStatus = AssignmentStatus.PENDING,
    driver_id: str = "D1",
) -> Assignment:
    interval = BusyInterval(JobKey(reservation_id, leg), at(9), at(10))
    return Assignment(
        assignment_id,
        ConfirmedAssignment(driver_id, Terminal.T1, interval),
        "M1",
        status,
    )


class JsonStoreTestCase(TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.write("drivers.json", DRIVERS)
        self.write("driver_availability.json", AVAILABILITY)
        self.write("driver_jobs.json", JOBS)
        self.write("assignments.json", ASSIGNMENTS)

    def write(self, name, data):
        (self.dir / name).write_text(json.dumps(data), encoding="utf-8")

    def snapshot(self) -> dict[str, str]:
        return {p.name: p.read_text(encoding="utf-8") for p in self.dir.iterdir()}


class ReadTest(JsonStoreTestCase):
    def test_기사는_가맹점으로_거른다(self):
        drivers = run(JsonStore(self.dir).list_drivers("CO1"))
        self.assertEqual(
            drivers, [Driver("D1", "기사1", "010-1"), Driver("D2", "기사2", "")]
        )
        self.assertEqual(drivers[0].phone, "010-1")
        self.assertEqual(drivers[1].phone, "")
        self.assertEqual(
            [d.driver_id for d in run(JsonStore(self.dir).list_drivers("CO2"))], ["D9"]
        )
        self.assertEqual(run(JsonStore(self.dir).list_drivers("CO3")), [])

    def test_근무표는_가맹점과_날짜로_거르고_근무_시간을_담는다(self):
        rows = run(JsonStore(self.dir).list_availability("CO1", DAY))
        self.assertEqual(
            rows,
            [
                Agent2Availability("D1", True, Shift.MORNING, time(5, 0), time(11, 0)),
                Agent2Availability("D2", False, Shift.ALL_DAY, time(5, 0), time(19, 0)),
            ],
        )
        self.assertTrue(all(isinstance(r, Agent2Availability) for r in rows))
        other = run(JsonStore(self.dir).list_availability("CO1", OTHER_DAY))
        self.assertEqual([r.driver_id for r in other], ["D3"])
        self.assertEqual(
            run(JsonStore(self.dir).list_availability("CO1", date(2027, 2, 1))), []
        )

    def test_근무_시간과_shift가_없으면_기본값이다(self):
        self.write(
            "driver_availability.json",
            [
                {
                    "driver_id": "D1",
                    "company_id": "CO1",
                    "work_date": "2027-01-05",
                    "available": True,
                }
            ],
        )
        (row,) = run(JsonStore(self.dir).list_availability("CO1", DAY))
        self.assertEqual(row, Agent2Availability("D1", True, Shift.ALL_DAY, None, None))

    def test_작업은_가맹점과_날짜로_거르고_변환한다(self):
        jobs = run(JsonStore(self.dir).list_jobs("CO1", DAY))
        self.assertEqual(
            jobs,
            [
                DriverJob("R1", Leg.INTAKE, Terminal.T1, at(9), Handover.FACE_TO_FACE),
                DriverJob("R2", Leg.RELEASE, Terminal.T2, at(10), Handover.CONTACTLESS),
            ],
        )
        self.assertEqual(
            [
                j.reservation_id
                for j in run(JsonStore(self.dir).list_jobs("CO1", OTHER_DAY))
            ],
            ["R3"],
        )
        self.assertEqual(
            [j.reservation_id for j in run(JsonStore(self.dir).list_jobs("CO2", DAY))],
            ["R9"],
        )

    def test_작업의_work_date_열로만_거른다(self):
        # UTC 표기라 약속 시각의 날짜(01-04)가 다르지만 work_date 열이 01-05이면 01-05 작업
        rows = [{**JOBS[0], "scheduled_at": "2027-01-04T15:00:00+00:00"}]
        self.write("driver_jobs.json", rows)
        (job,) = run(JsonStore(self.dir).list_jobs("CO1", DAY))
        self.assertEqual(job.scheduled_at, at(0))
        self.assertEqual(
            run(JsonStore(self.dir).list_jobs("CO1", date(2027, 1, 4))), []
        )

    def test_배정은_가맹점과_날짜로_거르고_변환한다(self):
        (found,) = run(JsonStore(self.dir).list_by_date("CO1", DAY))
        self.assertEqual(found.assignment_id, "A1")
        self.assertEqual(found.assigned_by, "M1")
        self.assertEqual(found.status, AssignmentStatus.COMPLETED)
        self.assertEqual(
            found.detail,
            ConfirmedAssignment(
                "D1",
                Terminal.T1,
                BusyInterval(JobKey("OLD", Leg.RELEASE), at(7), at(8)),
            ),
        )
        ids = [
            a.assignment_id
            for a in run(JsonStore(self.dir).list_by_date("CO1", OTHER_DAY))
        ]
        self.assertEqual(ids, ["A2"])
        ids = [
            a.assignment_id for a in run(JsonStore(self.dir).list_by_date("CO2", DAY))
        ]
        self.assertEqual(ids, ["A9"])

    def test_해제된_배정도_조회한다(self):
        rows = [{**ASSIGNMENTS[0], "status": "RELEASED"}]
        self.write("assignments.json", rows)
        (found,) = run(JsonStore(self.dir).list_by_date("CO1", DAY))
        self.assertEqual(found.status, AssignmentStatus.RELEASED)

    def test_배정_파일을_생략하면_빈_테이블이다(self):
        (self.dir / "assignments.json").unlink()
        store = JsonStore(self.dir)
        self.assertEqual(run(store.list_by_date("CO1", DAY)), [])

    def test_파일의_행_순서를_유지한다(self):
        ids = [
            r.driver_id for r in run(JsonStore(self.dir).list_availability("CO1", DAY))
        ]
        self.assertEqual(ids, ["D1", "D2"])


class ErrorTest(JsonStoreTestCase):
    def test_필수_파일이_없으면_실패한다(self):
        for name in REQUIRED_FILES:
            with self.subTest(name=name):
                backup = (self.dir / name).read_text(encoding="utf-8")
                (self.dir / name).unlink()
                with self.assertRaises(FileNotFoundError):
                    JsonStore(self.dir)
                (self.dir / name).write_text(backup, encoding="utf-8")

    def test_오프셋_없는_작업_시각은_거부한다(self):
        self.write(
            "driver_jobs.json", [{**JOBS[0], "scheduled_at": "2027-01-05T09:00:00"}]
        )
        with self.assertRaises(ValueError):
            run(JsonStore(self.dir).list_jobs("CO1", DAY))

    def test_배정의_오프셋_없는_시각도_거부한다(self):
        for column in ("start", "end"):
            with self.subTest(column=column):
                self.write(
                    "assignments.json",
                    [{**ASSIGNMENTS[0], column: "2027-01-05T08:00"}],
                )
                with self.assertRaises(ValueError):
                    run(JsonStore(self.dir).list_by_date("CO1", DAY))

    def test_알_수_없는_enum_값은_거부한다(self):
        cases = {
            "driver_jobs.json": ([{**JOBS[0], "leg": "INTAKEE"}], "list_jobs"),
            "driver_availability.json": (
                [{**AVAILABILITY[0], "shift": "NIGHT"}],
                "list_availability",
            ),
            "assignments.json": (
                [{**ASSIGNMENTS[0], "status": "DONE"}],
                "list_by_date",
            ),
        }
        for name, (rows, method) in cases.items():
            with self.subTest(name=name):
                self.write(name, rows)
                with self.assertRaises(ValueError):
                    run(getattr(JsonStore(self.dir), method)("CO1", DAY))

    def test_잘못된_근무_시각과_출근_값은_거부한다(self):
        for column, value in (("work_start", "아침"), ("available", "false")):
            with self.subTest(column=column):
                self.write(
                    "driver_availability.json",
                    [{**AVAILABILITY[0], column: value}],
                )
                with self.assertRaises(ValueError):
                    run(JsonStore(self.dir).list_availability("CO1", DAY))

    def test_다른_가맹점의_잘못된_행은_읽지_않는다(self):
        self.write(
            "driver_jobs.json",
            [JOBS[0], {**JOBS[3], "scheduled_at": "2027-01-05T09:00:00"}],
        )
        self.assertEqual(len(run(JsonStore(self.dir).list_jobs("CO1", DAY))), 1)

    def test_필수_열이_없으면_거부한다(self):
        row = {k: v for k, v in JOBS[0].items() if k != "terminal"}
        self.write("driver_jobs.json", [row])
        with self.assertRaises(ValueError):
            run(JsonStore(self.dir).list_jobs("CO1", DAY))

    def test_행_목록이_아니면_거부한다(self):
        self.write("drivers.json", {"id": "D1"})
        with self.assertRaises(ValueError):
            JsonStore(self.dir)


class MemoryWriteTest(JsonStoreTestCase):
    def test_기사를_등록하되_같은_번호는_그대로_둔다(self):
        store = JsonStore(self.dir)
        before = self.snapshot()
        run(store.add_drivers("CO1", [Driver("D1", "새이름"), Driver("D3", "기사3")]))
        drivers = run(store.list_drivers("CO1"))
        self.assertEqual([d.driver_id for d in drivers], ["D1", "D2", "D3"])
        self.assertEqual(drivers[0].name, "기사1")
        self.assertEqual(run(store.list_drivers("CO2"))[0].driver_id, "D9")
        self.assertEqual(self.snapshot(), before)

    def test_다른_가맹점에는_같은_번호도_등록한다(self):
        store = JsonStore(self.dir)
        run(store.add_drivers("CO2", [Driver("D1", "다른 가맹점 기사")]))
        self.assertEqual(
            [d.driver_id for d in run(store.list_drivers("CO2"))], ["D9", "D1"]
        )
        self.assertEqual(run(store.list_drivers("CO1"))[0].name, "기사1")

    def test_근무표는_그날만_새_내용으로_교체한다(self):
        store = JsonStore(self.dir)
        before = self.snapshot()
        run(
            store.save_availability(
                "CO1",
                DAY,
                [
                    Agent2Availability(
                        "D5", True, Shift.AFTERNOON, time(13, 0), time(19, 0)
                    ),
                    DriverAvailability("D6", False),
                ],
            )
        )
        self.assertEqual(
            run(store.list_availability("CO1", DAY)),
            [
                Agent2Availability(
                    "D5", True, Shift.AFTERNOON, time(13, 0), time(19, 0)
                ),
                Agent2Availability("D6", False, Shift.ALL_DAY, None, None),
            ],
        )
        self.assertEqual(
            [r.driver_id for r in run(store.list_availability("CO1", OTHER_DAY))],
            ["D3"],
        )
        self.assertEqual(
            [r.driver_id for r in run(store.list_availability("CO2", DAY))], ["D9"]
        )
        self.assertEqual(self.snapshot(), before)

    def test_배정은_번호가_같으면_수정하고_아니면_추가한다(self):
        store = JsonStore(self.dir)
        before = self.snapshot()
        done = assignment("A1", "OLD", Leg.RELEASE, AssignmentStatus.RELEASED)
        run(store.save_all("CO1", DAY, [done, assignment("A3", "R1")]))
        saved = {a.assignment_id: a for a in run(store.list_by_date("CO1", DAY))}
        self.assertEqual(list(saved), ["A1", "A3"])
        self.assertEqual(saved["A1"].status, AssignmentStatus.RELEASED)
        self.assertEqual(saved["A3"].detail.interval.job_key, JobKey("R1", Leg.INTAKE))
        self.assertEqual(
            [a.assignment_id for a in run(store.list_by_date("CO2", DAY))], ["A9"]
        )
        self.assertEqual(self.snapshot(), before)

    def test_해제되지_않은_같은_작업이_있으면_충돌이고_아무것도_저장하지_않는다(self):
        store = JsonStore(self.dir)
        run(store.save_all("CO1", DAY, [assignment("A3", "R1")]))
        with self.assertRaises(AssignmentConflict):
            run(
                store.save_all(
                    "CO1", DAY, [assignment("A4", "R2"), assignment("A5", "R1")]
                )
            )
        ids = [a.assignment_id for a in run(store.list_by_date("CO1", DAY))]
        self.assertEqual(ids, ["A1", "A3"])

    def test_같은_묶음_안의_같은_작업도_충돌이다(self):
        store = JsonStore(self.dir)
        with self.assertRaises(AssignmentConflict):
            run(
                store.save_all(
                    "CO1", DAY, [assignment("A3", "R1"), assignment("A4", "R1")]
                )
            )
        self.assertEqual(
            [a.assignment_id for a in run(store.list_by_date("CO1", DAY))], ["A1"]
        )

    def test_해제된_배정이_있으면_같은_작업을_다시_배정할_수_있다(self):
        store = JsonStore(self.dir)
        run(
            store.save_all(
                "CO1",
                DAY,
                [assignment("A3", "R1", status=AssignmentStatus.RELEASED)],
            )
        )
        run(store.save_all("CO1", DAY, [assignment("A4", "R1", driver_id="D2")]))
        saved = {a.assignment_id: a for a in run(store.list_by_date("CO1", DAY))}
        self.assertEqual(saved["A3"].status, AssignmentStatus.RELEASED)
        self.assertEqual(saved["A4"].detail.driver_id, "D2")

    def test_작업이_같아도_입고와_출고는_다른_작업이다(self):
        store = JsonStore(self.dir)
        run(
            store.save_all(
                "CO1",
                DAY,
                [
                    assignment("A3", "R1", Leg.INTAKE),
                    assignment("A4", "R1", Leg.RELEASE),
                ],
            )
        )
        self.assertEqual(len(run(store.list_by_date("CO1", DAY))), 3)

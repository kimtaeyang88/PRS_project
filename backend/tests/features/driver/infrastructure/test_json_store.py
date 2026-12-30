import asyncio
import json
import tempfile
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from unittest import TestCase

from features.driver.domain.assignment import Assignment, AssignmentConflict
from features.driver.domain.driver import (
    ConfirmedAssignment,
    Driver,
    DriverAvailability,
    WorkWindow,
)
from features.driver.domain.enums import (
    AssignmentStatus,
    Handover,
    Leg,
    Shift,
    Terminal,
)
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.infrastructure.json_store import JsonStore

KST = timezone(timedelta(hours=9))
DAY = date(2027, 1, 5)
OTHER_DAY = date(2027, 1, 6)

DRIVERS = [
    {"id": "D1", "company_id": "AA", "name": "기사1", "phone": "010-1"},
    {"id": "D2", "company_id": "AA", "name": "기사2", "phone": ""},
    {"id": "D9", "company_id": "AB", "name": "기사9", "phone": "010-9"},
]
AVAILABILITY = [
    {
        "driver_id": "D1",
        "company_id": "AA",
        "work_date": "2027-01-05",
        "available": True,
        "shift": "MORNING",
        "work_windows": [
            {"start": "2027-01-05T05:00:00+09:00", "end": "2027-01-05T11:00:00+09:00"}
        ],
    },
    {
        "driver_id": "D2",
        "company_id": "AA",
        "work_date": "2027-01-05",
        "available": False,
        "shift": "ALL_DAY",
        "work_windows": [
            {"start": "2027-01-05T05:00:00+09:00", "end": "2027-01-05T19:00:00+09:00"}
        ],
    },
    {
        "driver_id": "D2",
        "company_id": "AA",
        "work_date": "2027-01-06",
        "available": True,
        "shift": "ALL_DAY",
        "work_windows": [
            {"start": "2027-01-06T05:00:00+09:00", "end": "2027-01-06T19:00:00+09:00"}
        ],
    },
    {
        "driver_id": "D9",
        "company_id": "AB",
        "work_date": "2027-01-05",
        "available": True,
        "shift": "ALL_DAY",
        "work_windows": [
            {"start": "2027-01-05T05:00:00+09:00", "end": "2027-01-05T19:00:00+09:00"}
        ],
    },
]
JOBS = [
    {
        "reservation_id": "R1",
        "company_id": "AA",
        "work_date": "2027-01-05",
        "leg": "INTAKE",
        "terminal": "T1",
        "scheduled_at": "2027-01-05T09:00:00+09:00",
        "handover": "FACE_TO_FACE",
    },
    {
        "reservation_id": "R2",
        "company_id": "AA",
        "work_date": "2027-01-05",
        "leg": "RELEASE",
        "terminal": "T2",
        "scheduled_at": "2027-01-05T10:00:00+09:00",
        "handover": "CONTACTLESS",
    },
    {
        "reservation_id": "R3",
        "company_id": "AA",
        "work_date": "2027-01-06",
        "leg": "INTAKE",
        "terminal": "T1",
        "scheduled_at": "2027-01-06T09:00:00+09:00",
        "handover": "FACE_TO_FACE",
    },
    {
        "reservation_id": "R9",
        "company_id": "AB",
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
        "company_id": "AA",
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
        "company_id": "AA",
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
        "company_id": "AB",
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


def win(start_hour: int, end_hour: int, day: date = DAY) -> WorkWindow:
    return WorkWindow(at(start_hour, 0, day), at(end_hour, 0, day))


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
        drivers = run(JsonStore(self.dir).list_drivers("AA"))
        self.assertEqual(
            drivers, [Driver("D1", "기사1", "010-1"), Driver("D2", "기사2", "")]
        )
        self.assertEqual(drivers[0].phone, "010-1")
        self.assertEqual(drivers[1].phone, "")
        self.assertEqual(
            [d.driver_id for d in run(JsonStore(self.dir).list_drivers("AB"))], ["D9"]
        )
        self.assertEqual(run(JsonStore(self.dir).list_drivers("AC")), [])

    def test_근무표는_가맹점과_날짜로_거르고_근무_구간을_담는다(self):
        rows = run(JsonStore(self.dir).list_availability("AA", DAY))
        self.assertEqual(
            rows,
            [
                DriverAvailability("D1", True, Shift.MORNING, (win(5, 11),)),
                DriverAvailability("D2", False, Shift.ALL_DAY, (win(5, 19),)),
            ],
        )
        self.assertTrue(all(isinstance(r, DriverAvailability) for r in rows))
        other = run(JsonStore(self.dir).list_availability("AA", OTHER_DAY))
        self.assertEqual([r.driver_id for r in other], ["D2"])
        self.assertEqual(
            run(JsonStore(self.dir).list_availability("AA", date(2027, 2, 1))), []
        )

    def test_출근_가능한_행에_work_windows_열이_없으면_저장소_오류다(self):
        self.write(
            "driver_availability.json",
            [
                {
                    "driver_id": "D1",
                    "company_id": "AA",
                    "work_date": "2027-01-05",
                    "available": True,
                }
            ],
        )
        with self.assertRaises(ValueError) as caught:
            run(JsonStore(self.dir).list_availability("AA", DAY))
        # 메시지에는 파일·행 식별자와 열 이름만 담는다
        self.assertEqual(
            str(caught.exception),
            "driver_availability.json 행 driver_id=D1: 필수 열이 없습니다: work_windows",
        )

    def test_결근_행은_work_windows_열이_없어도_되고_shift_기본값은_종일이다(self):
        self.write(
            "driver_availability.json",
            [
                {
                    "driver_id": "D1",
                    "company_id": "AA",
                    "work_date": "2027-01-05",
                    "available": False,
                },
                {
                    "driver_id": "D2",
                    "company_id": "AA",
                    "work_date": "2027-01-05",
                    "available": True,
                    "work_windows": [],
                },
            ],
        )
        rows = run(JsonStore(self.dir).list_availability("AA", DAY))
        self.assertEqual(
            rows,
            [
                DriverAvailability("D1", False, Shift.ALL_DAY, ()),
                DriverAvailability("D2", True, Shift.ALL_DAY, ()),
            ],
        )

    def test_옛_work_start_work_end_열은_읽지_않는다(self):
        self.write(
            "driver_availability.json",
            [{**AVAILABILITY[0], "work_start": "05:00", "work_end": "11:00"}],
        )
        (found,) = run(JsonStore(self.dir).list_availability("AA", DAY))
        self.write("driver_availability.json", [AVAILABILITY[0]])
        (plain,) = run(JsonStore(self.dir).list_availability("AA", DAY))
        # 옛 열이 있어도 없는 것과 같다 (work_windows 열의 구간만 쓴다)
        self.assertEqual(found, plain)
        self.assertEqual(len(found.work_windows), 1)

    def test_근무_구간은_병합해_시작_순으로_읽는다(self):
        def w(start, end):
            return {
                "start": f"2027-01-05T{start}:00+09:00",
                "end": f"2027-01-05T{end}:00+09:00",
            }

        windows = [
            w("14:00", "16:00"),
            w("05:00", "08:00"),
            w("08:00", "09:00"),
            w("07:00", "08:30"),
        ]
        self.write(
            "driver_availability.json",
            [{**AVAILABILITY[0], "work_windows": windows}],
        )
        (found,) = run(JsonStore(self.dir).list_availability("AA", DAY))
        self.assertEqual(found.work_windows, (win(5, 9), win(14, 16)))

    def test_자정을_넘는_구간은_시작일의_근무로_읽는다(self):
        night = {
            "start": "2027-01-05T22:00:00+09:00",
            "end": "2027-01-06T02:00:00+09:00",
        }
        self.write(
            "driver_availability.json",
            [{**AVAILABILITY[0], "work_windows": [night]}],
        )
        (found,) = run(JsonStore(self.dir).list_availability("AA", DAY))
        self.assertEqual(
            found.work_windows,
            (WorkWindow(at(22), at(2, 0, OTHER_DAY)),),
        )

    def test_다른_시간대_표기도_한국_날짜로_근무일을_판단한다(self):
        # 2027-01-04T20:00Z = 2027-01-05 05:00 KST
        utc = {
            "start": "2027-01-04T20:00:00+00:00",
            "end": "2027-01-05T02:00:00+00:00",
        }
        self.write(
            "driver_availability.json",
            [{**AVAILABILITY[0], "work_windows": [utc]}],
        )
        (found,) = run(JsonStore(self.dir).list_availability("AA", DAY))
        self.assertEqual(found.work_windows[0].start, at(5))

    def test_근무_구간이_빈_목록이면_구간_없음이다(self):
        self.write(
            "driver_availability.json",
            [{**AVAILABILITY[0], "work_windows": []}],
        )
        (found,) = run(JsonStore(self.dir).list_availability("AA", DAY))
        self.assertEqual(found.work_windows, ())

    def test_작업은_가맹점과_날짜로_거르고_변환한다(self):
        jobs = run(JsonStore(self.dir).list_jobs("AA", DAY))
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
                for j in run(JsonStore(self.dir).list_jobs("AA", OTHER_DAY))
            ],
            ["R3"],
        )
        self.assertEqual(
            [j.reservation_id for j in run(JsonStore(self.dir).list_jobs("AB", DAY))],
            ["R9"],
        )

    def test_작업의_work_date_열로만_거른다(self):
        # UTC 표기라 약속 시각의 날짜(01-04)가 다르지만 work_date 열이 01-05이면 01-05 작업
        rows = [{**JOBS[0], "scheduled_at": "2027-01-04T15:00:00+00:00"}]
        self.write("driver_jobs.json", rows)
        (job,) = run(JsonStore(self.dir).list_jobs("AA", DAY))
        self.assertEqual(job.scheduled_at, at(0))
        self.assertEqual(run(JsonStore(self.dir).list_jobs("AA", date(2027, 1, 4))), [])

    def test_배정은_가맹점과_날짜로_거르고_변환한다(self):
        (found,) = run(JsonStore(self.dir).list_by_date("AA", DAY))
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
            for a in run(JsonStore(self.dir).list_by_date("AA", OTHER_DAY))
        ]
        self.assertEqual(ids, ["A2"])
        ids = [
            a.assignment_id for a in run(JsonStore(self.dir).list_by_date("AB", DAY))
        ]
        self.assertEqual(ids, ["A9"])

    def test_해제된_배정도_조회한다(self):
        rows = [{**ASSIGNMENTS[0], "status": "RELEASED"}]
        self.write("assignments.json", rows)
        (found,) = run(JsonStore(self.dir).list_by_date("AA", DAY))
        self.assertEqual(found.status, AssignmentStatus.RELEASED)

    def test_배정_파일을_생략하면_빈_테이블이다(self):
        (self.dir / "assignments.json").unlink()
        store = JsonStore(self.dir)
        self.assertEqual(run(store.list_by_date("AA", DAY)), [])

    def test_파일의_행_순서를_유지한다(self):
        ids = [
            r.driver_id for r in run(JsonStore(self.dir).list_availability("AA", DAY))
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

    def test_필수_파일_없음_메시지에는_파일_이름만_담고_경로는_담지_않는다(self):
        for name in REQUIRED_FILES:
            with self.subTest(name=name):
                backup = (self.dir / name).read_text(encoding="utf-8")
                (self.dir / name).unlink()
                with self.assertRaises(FileNotFoundError) as caught:
                    JsonStore(self.dir)
                message = str(caught.exception)
                self.assertEqual(message, f"필수 파일이 없습니다: {name}")
                self.assertNotIn(str(self.dir), message)
                (self.dir / name).write_text(backup, encoding="utf-8")

    def test_오프셋_없는_작업_시각은_거부한다(self):
        self.write(
            "driver_jobs.json", [{**JOBS[0], "scheduled_at": "2027-01-05T09:00:00"}]
        )
        with self.assertRaises(ValueError):
            run(JsonStore(self.dir).list_jobs("AA", DAY))

    def test_배정의_오프셋_없는_시각도_거부한다(self):
        for column in ("start", "end"):
            with self.subTest(column=column):
                self.write(
                    "assignments.json",
                    [{**ASSIGNMENTS[0], column: "2027-01-05T08:00"}],
                )
                with self.assertRaises(ValueError):
                    run(JsonStore(self.dir).list_by_date("AA", DAY))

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
                    run(getattr(JsonStore(self.dir), method)("AA", DAY))

    def test_잘못된_출근_값은_거부한다(self):
        self.write(
            "driver_availability.json", [{**AVAILABILITY[0], "available": "false"}]
        )
        with self.assertRaises(ValueError):
            run(JsonStore(self.dir).list_availability("AA", DAY))

    def test_잘못된_근무_구간은_거부한다(self):
        good = {
            "start": "2027-01-05T05:00:00+09:00",
            "end": "2027-01-05T11:00:00+09:00",
        }
        cases = {
            "시간대 없음": [{**good, "start": "2027-01-05T05:00:00"}],
            "시작이 종료와 같음": [{**good, "end": good["start"]}],
            "시작이 종료보다 늦음": [{"start": good["end"], "end": good["start"]}],
            "시작일이 근무일과 다름": [
                {
                    "start": "2027-01-06T05:00:00+09:00",
                    "end": "2027-01-06T11:00:00+09:00",
                }
            ],
            "KST로 바꾸면 다음 날(UTC 05일 20시 = KST 06일 05시)": [
                {
                    "start": "2027-01-05T20:00:00+00:00",
                    "end": "2027-01-05T23:00:00+00:00",
                }
            ],
            "시작 열 없음": [{"end": good["end"]}],
            "구간이 객체가 아님": ["05:00"],
            "목록이 아님": {"start": good["start"], "end": good["end"]},
            "근무 시각이 문자열이 아님": [{"start": 5, "end": 11}],
        }
        for name, windows in cases.items():
            with self.subTest(name=name):
                self.write(
                    "driver_availability.json",
                    [{**AVAILABILITY[0], "work_windows": windows}],
                )
                with self.assertRaises(ValueError):
                    run(JsonStore(self.dir).list_availability("AA", DAY))

    def test_다른_가맹점의_잘못된_행은_읽지_않는다(self):
        self.write(
            "driver_jobs.json",
            [JOBS[0], {**JOBS[3], "scheduled_at": "2027-01-05T09:00:00"}],
        )
        self.assertEqual(len(run(JsonStore(self.dir).list_jobs("AA", DAY))), 1)

    def test_필수_열이_없으면_거부한다(self):
        row = {k: v for k, v in JOBS[0].items() if k != "terminal"}
        self.write("driver_jobs.json", [row])
        with self.assertRaises(ValueError):
            run(JsonStore(self.dir).list_jobs("AA", DAY))

    def test_행_목록이_아니면_거부한다(self):
        self.write("drivers.json", {"id": "D1"})
        with self.assertRaises(ValueError):
            JsonStore(self.dir)


TABLES = {
    "drivers.json": DRIVERS,
    "driver_availability.json": AVAILABILITY,
    "driver_jobs.json": JOBS,
    "assignments.json": ASSIGNMENTS,
}


class ValidationTest(JsonStoreTestCase):
    """조용히 빠지는 틀린 데이터는 JsonStore를 만들 때 거부한다."""

    def write(self, name, data):
        # 하위 테스트마다 한 가지만 틀리도록 먼저 모든 파일을 올바른 값으로 되돌린다
        for table, rows in TABLES.items():
            super().write(table, rows)
        super().write(name, data)

    def test_company_id가_문자열이_아니면_거부한다(self):
        for name, rows in TABLES.items():
            for bad in (1, None, ["AA"]):
                with self.subTest(name=name, bad=bad):
                    self.write(name, [{**rows[0], "company_id": bad}, *rows[1:]])
                    with self.assertRaisesRegex(ValueError, f"{name}.*company_id"):
                        JsonStore(self.dir)

    def test_company_id가_가맹점_코드_규칙에_맞지_않으면_거부한다(self):
        # 영문 대문자 2자리가 아닌 값 (소문자, 3자리, 숫자 포함, 한 자리, 빈 값, 개행)
        for name, rows in TABLES.items():
            for bad in ("aa", "ABC", "A1", "AA1", "A", "", "AA\n"):
                with self.subTest(name=name, bad=bad):
                    self.write(name, [{**rows[0], "company_id": bad}, *rows[1:]])
                    with self.assertRaisesRegex(
                        ValueError, f"{name}.*company_id"
                    ) as caught:
                        JsonStore(self.dir)
                    # 메시지는 위치(파일·행 식별자)와 열 이름뿐이고 값은 붙지 않는다
                    self.assertTrue(
                        str(caught.exception).endswith(
                            ": company_id는 영문 대문자 2자리여야 합니다"
                        )
                    )

    def test_company_id_열이_없으면_거부한다(self):
        for name, rows in TABLES.items():
            with self.subTest(name=name):
                row = {k: v for k, v in rows[0].items() if k != "company_id"}
                self.write(name, [row, *rows[1:]])
                with self.assertRaisesRegex(ValueError, f"{name}.*company_id"):
                    JsonStore(self.dir)

    def test_work_date가_YYYY_MM_DD_문자열이_아니면_거부한다(self):
        bad_values = [
            "2027-1-5",
            "2027-01-5",
            "20270105",
            "2027-01-05T00:00:00",
            "2027-02-30",
            " 2027-01-05",
            20270105,
            None,
        ]
        for name in (
            "driver_availability.json",
            "driver_jobs.json",
            "assignments.json",
        ):
            rows = TABLES[name]
            for bad in bad_values:
                with self.subTest(name=name, bad=bad):
                    self.write(name, [{**rows[0], "work_date": bad}, *rows[1:]])
                    with self.assertRaisesRegex(ValueError, f"{name}.*work_date"):
                        JsonStore(self.dir)

    def test_work_date_열이_없으면_거부한다(self):
        for name in (
            "driver_availability.json",
            "driver_jobs.json",
            "assignments.json",
        ):
            with self.subTest(name=name):
                rows = TABLES[name]
                row = {k: v for k, v in rows[0].items() if k != "work_date"}
                self.write(name, [row, *rows[1:]])
                with self.assertRaisesRegex(ValueError, f"{name}.*work_date"):
                    JsonStore(self.dir)

    def test_drivers에는_work_date가_없어도_된다(self):
        self.assertNotIn("work_date", DRIVERS[0])
        JsonStore(self.dir)

    def test_drivers에_없는_기사의_근무표와_배정은_거부한다(self):
        cases = {
            "driver_availability.json": AVAILABILITY[0],
            "assignments.json": ASSIGNMENTS[0],
        }
        for name, row in cases.items():
            with self.subTest(name=name, case="없는 기사"):
                self.write(name, [{**row, "driver_id": "D404"}])
                with self.assertRaisesRegex(ValueError, f"{name}.*D404"):
                    JsonStore(self.dir)

    def test_다른_가맹점에만_있는_기사의_행은_거부한다(self):
        # D9는 AB의 기사이므로 AA의 근무표 / 배정에 쓸 수 없다
        cases = {
            "driver_availability.json": AVAILABILITY[0],
            "assignments.json": ASSIGNMENTS[0],
        }
        for name, row in cases.items():
            with self.subTest(name=name):
                self.write(name, [{**row, "driver_id": "D9"}])
                with self.assertRaisesRegex(ValueError, f"{name}.*D9"):
                    JsonStore(self.dir)

    def test_기사_행에_id가_없으면_거부한다(self):
        self.write("drivers.json", [{"company_id": "AA", "name": "기사"}])
        with self.assertRaisesRegex(ValueError, "drivers.json.*id"):
            JsonStore(self.dir)

    def test_배정_구간의_종료가_시작보다_늦지_않으면_거부한다(self):
        # A1은 07:00~08:00. 종료를 시작과 같게(07:00), 시작보다 빠르게(06:59) 바꾸면 거부
        for end in ("2027-01-05T07:00:00+09:00", "2027-01-05T06:59:00+09:00"):
            with self.subTest(end=end):
                self.write("assignments.json", [{**ASSIGNMENTS[0], "end": end}])
                with self.assertRaises(ValueError) as caught:
                    JsonStore(self.dir)
                self.assertEqual(
                    str(caught.exception),
                    "assignments.json 행 id=A1: 종료 시각이 시작 시각보다 늦어야 합니다",
                )

    def test_시각_표기가_다른_배정도_순간으로_비교해_거부한다(self):
        # 시작 07:00+09:00은 전날 22:00Z, 종료 2027-01-04T22:00:00+00:00과 같은 순간
        end = "2027-01-04T22:00:00+00:00"
        self.write("assignments.json", [{**ASSIGNMENTS[0], "end": end}])
        with self.assertRaisesRegex(ValueError, "종료 시각"):
            JsonStore(self.dir)

    def test_배정_구간의_종료가_1초라도_늦으면_통과한다(self):
        end = "2027-01-05T07:00:01+09:00"
        self.write("assignments.json", [{**ASSIGNMENTS[0], "end": end}])
        self.assertIsNotNone(JsonStore(self.dir))

    def test_시작_종료가_읽히지_않는_배정은_구간_검사_대신_읽을_때_오류가_난다(self):
        row = {k: v for k, v in ASSIGNMENTS[0].items() if k != "end"}
        self.write("assignments.json", [row])
        store = JsonStore(self.dir)
        with self.assertRaisesRegex(ValueError, "필수 열이 없습니다: end"):
            run(store.list_by_date("AA", DAY))

    def test_같은_가맹점의_같은_기사_id가_두_번_있으면_거부한다(self):
        for rows in (
            [*DRIVERS, {**DRIVERS[0], "name": "다른이름"}],
            [*DRIVERS, {**DRIVERS[0], "id": 1}, {**DRIVERS[0], "id": "1"}],  # 1과 "1"
        ):
            with self.subTest(rows=len(rows)):
                self.write("drivers.json", rows)
                with self.assertRaises(ValueError) as caught:
                    JsonStore(self.dir)
                message = str(caught.exception)
                self.assertIn("drivers.json", message)
                self.assertIn("같은 행이 두 번", message)
                self.assertIn("company_id=AA", message)
                for secret in ("010-1", "기사1", "다른이름"):
                    self.assertNotIn(secret, message)

    def test_기사_id_중복_메시지는_가맹점과_id만_알린다(self):
        self.write("drivers.json", [*DRIVERS, DRIVERS[1]])
        with self.assertRaises(ValueError) as caught:
            JsonStore(self.dir)
        self.assertEqual(
            str(caught.exception),
            "drivers.json 행 id=D2: 같은 행이 두 번 있습니다 (company_id=AA, id=D2)",
        )

    def test_다른_가맹점이면_같은_기사_id도_통과한다(self):
        self.write("drivers.json", [*DRIVERS, {**DRIVERS[0], "company_id": "AB"}])
        store = JsonStore(self.dir)
        self.assertEqual(
            [d.driver_id for d in run(store.list_drivers("AB"))], ["D9", "D1"]
        )

    def test_올바른_데이터는_통과한다(self):
        store = JsonStore(self.dir)
        self.assertEqual(len(run(store.list_availability("AA", DAY))), 2)

    def test_근무표_저장은_등록되지_않은_기사를_거부하고_아무것도_바꾸지_않는다(self):
        store = JsonStore(self.dir)
        before = run(store.list_availability("AA", DAY))
        for driver_id in ("D404", "D9"):  # D9는 다른 가맹점 기사
            with self.subTest(driver_id=driver_id):
                with self.assertRaisesRegex(ValueError, driver_id):
                    run(
                        store.save_availability(
                            "AA",
                            DAY,
                            [
                                DriverAvailability(
                                    "D1", True, work_windows=(win(5, 19),)
                                ),
                                DriverAvailability(
                                    driver_id, True, work_windows=(win(5, 19),)
                                ),
                            ],
                        )
                    )
                self.assertEqual(run(store.list_availability("AA", DAY)), before)

    def test_근무표_저장은_새로_등록한_기사를_받는다(self):
        store = JsonStore(self.dir)
        run(store.add_drivers("AA", [Driver("D5", "기사5")]))
        run(
            store.save_availability(
                "AA",
                DAY,
                [DriverAvailability("D5", True, work_windows=(win(9, 18),))],
            )
        )
        self.assertEqual(
            [r.driver_id for r in run(store.list_availability("AA", DAY))], ["D5"]
        )

    def test_배정_저장은_등록되지_않은_기사를_거부하고_아무것도_저장하지_않는다(self):
        store = JsonStore(self.dir)
        for driver_id in ("D404", "D9"):
            with self.subTest(driver_id=driver_id):
                with self.assertRaisesRegex(ValueError, driver_id):
                    run(
                        store.save_all(
                            "AA",
                            DAY,
                            [
                                assignment("A3", "R1"),
                                assignment("A4", "R2", driver_id=driver_id),
                            ],
                        )
                    )
                ids = [a.assignment_id for a in run(store.list_by_date("AA", DAY))]
                self.assertEqual(ids, ["A1"])

    def test_배정_저장은_종료가_시작보다_늦지_않으면_거부하고_아무것도_저장하지_않는다(
        self,
    ):
        store = JsonStore(self.dir)
        for start, end in ((at(9), at(9)), (at(10), at(9))):
            with self.subTest(start=start, end=end):
                bad = Assignment(
                    "A4",
                    ConfirmedAssignment(
                        "D1",
                        Terminal.T1,
                        BusyInterval(JobKey("R2", Leg.INTAKE), start, end),
                    ),
                    "M1",
                    AssignmentStatus.PENDING,
                )
                with self.assertRaises(ValueError) as caught:
                    run(store.save_all("AA", DAY, [assignment("A3", "R1"), bad]))
                self.assertEqual(
                    str(caught.exception),
                    "assignments.json 저장 행 id=A4: 종료 시각이 시작 시각보다 늦어야 합니다",
                )
                ids = [a.assignment_id for a in run(store.list_by_date("AA", DAY))]
                self.assertEqual(ids, ["A1"])


class ErrorMessageTest(JsonStoreTestCase):
    """오류 메시지에는 파일 이름·열 이름·행 식별자만 담고 개인정보(전화번호 등)는 담지 않는다."""

    SECRET = "010-1234-5678"

    def message_of(self, call) -> str:
        with self.assertRaises(ValueError) as caught:
            call()
        return str(caught.exception)

    def test_필수_열이_없으면_파일_열_행_식별자만_알린다(self):
        row = {"id": "D1", "company_id": "AA", "phone": self.SECRET}
        self.write("drivers.json", [row])
        self.write("driver_availability.json", [])
        self.write("assignments.json", [])
        message = self.message_of(lambda: run(JsonStore(self.dir).list_drivers("AA")))
        self.assertIn("drivers.json", message)
        self.assertIn("name", message)
        self.assertIn("D1", message)
        self.assertNotIn(self.SECRET, message)
        self.assertNotIn("company_id", message)

    def test_작업_행의_오류도_전화번호를_담지_않는다(self):
        base = {**JOBS[0], "phone": self.SECRET}
        cases = {
            "열 없음": {k: v for k, v in base.items() if k != "terminal"},
            "enum 오류": {**base, "leg": "INTAKEE"},
            "오프셋 없음": {**base, "scheduled_at": "2027-01-05T09:00:00"},
            "형식 오류": {**base, "scheduled_at": self.SECRET},
            "문자열 아님": {**base, "scheduled_at": {"phone": self.SECRET}},
        }
        for name, row in cases.items():
            with self.subTest(name=name):
                self.write("driver_jobs.json", [row])
                message = self.message_of(
                    lambda: run(JsonStore(self.dir).list_jobs("AA", DAY))
                )
                self.assertIn("driver_jobs.json", message)
                self.assertIn("R1", message)
                self.assertNotIn(self.SECRET, message)

    def test_근무표_행의_오류도_전화번호를_담지_않는다(self):
        base = {**AVAILABILITY[0], "phone": self.SECRET}
        windows = {
            "start": "2027-01-05T05:00:00+09:00",
            "end": "2027-01-05T11:00:00+09:00",
        }
        cases = {
            "출근 값": {**base, "available": self.SECRET},
            "shift": {**base, "shift": self.SECRET},
            "구간 목록 아님": {**base, "work_windows": {"phone": self.SECRET}},
            "구간 객체 아님": {**base, "work_windows": [self.SECRET]},
            "구간 열 없음": {**base, "work_windows": [{"phone": self.SECRET}]},
            "구간 시각": {**base, "work_windows": [{**windows, "start": self.SECRET}]},
            "구간 시작일": {
                **base,
                "work_windows": [
                    {
                        "start": "2027-01-06T05:00:00+09:00",
                        "end": "2027-01-06T11:00:00+09:00",
                    }
                ],
            },
        }
        for name, row in cases.items():
            with self.subTest(name=name):
                self.write("driver_availability.json", [row])
                message = self.message_of(
                    lambda: run(JsonStore(self.dir).list_availability("AA", DAY))
                )
                self.assertIn("driver_availability.json", message)
                self.assertIn("D1", message)
                self.assertNotIn(self.SECRET, message)

    def test_배정_행의_오류도_전화번호를_담지_않는다(self):
        base = {**ASSIGNMENTS[0], "phone": self.SECRET}
        cases = {
            "열 없음": {k: v for k, v in base.items() if k != "assigned_by"},
            "상태": {**base, "status": self.SECRET},
            "시각": {**base, "start": self.SECRET},
        }
        for name, row in cases.items():
            with self.subTest(name=name):
                self.write("assignments.json", [row])
                message = self.message_of(
                    lambda: run(JsonStore(self.dir).list_by_date("AA", DAY))
                )
                self.assertIn("assignments.json", message)
                self.assertIn("A1", message)
                self.assertNotIn(self.SECRET, message)

    def test_파일_형식_오류는_파일_이름만_알린다(self):
        (self.dir / "drivers.json").write_text("{not json", encoding="utf-8")
        message = self.message_of(lambda: JsonStore(self.dir))
        self.assertIn("drivers.json", message)
        self.write("drivers.json", [{"phone": self.SECRET}, "x"])
        message = self.message_of(lambda: JsonStore(self.dir))
        self.assertIn("drivers.json", message)
        self.assertNotIn(self.SECRET, message)
        self.assertNotIn(str(self.dir), message)


class MemoryWriteTest(JsonStoreTestCase):
    def test_기사를_등록하되_같은_번호는_그대로_둔다(self):
        store = JsonStore(self.dir)
        before = self.snapshot()
        run(store.add_drivers("AA", [Driver("D1", "새이름"), Driver("D3", "기사3")]))
        drivers = run(store.list_drivers("AA"))
        self.assertEqual([d.driver_id for d in drivers], ["D1", "D2", "D3"])
        self.assertEqual(drivers[0].name, "기사1")
        self.assertEqual(run(store.list_drivers("AB"))[0].driver_id, "D9")
        self.assertEqual(self.snapshot(), before)

    def test_다른_가맹점에는_같은_번호도_등록한다(self):
        store = JsonStore(self.dir)
        run(store.add_drivers("AB", [Driver("D1", "다른 가맹점 기사")]))
        self.assertEqual(
            [d.driver_id for d in run(store.list_drivers("AB"))], ["D9", "D1"]
        )
        self.assertEqual(run(store.list_drivers("AA"))[0].name, "기사1")

    def test_근무표_저장은_근무_구간이_없는_근무표도_빈_목록_열로_저장해_다시_읽는다(
        self,
    ):
        # 구간이 비면 shift 기준 시간이 구간 하나가 되므로 출근 가능인 근무표도 저장할 수 있다
        store = JsonStore(self.dir)
        run(
            store.save_availability(
                "AA",
                DAY,
                [
                    DriverAvailability("D2", True, work_windows=(win(9, 18),)),
                    DriverAvailability("D1", True, Shift.MORNING),
                ],
            )
        )
        self.assertEqual(
            run(store.list_availability("AA", DAY)),
            [
                DriverAvailability("D2", True, Shift.ALL_DAY, (win(9, 18),)),
                DriverAvailability("D1", True, Shift.MORNING, ()),
            ],
        )

    def test_근무표_저장은_결근인_근무표와_구간이_빈_근무표를_저장한다(
        self,
    ):
        store = JsonStore(self.dir)
        run(
            store.save_availability(
                "AA",
                DAY,
                [
                    DriverAvailability("D1", False, Shift.AFTERNOON),
                    DriverAvailability("D2", True),
                ],
            )
        )
        self.assertEqual(
            run(store.list_availability("AA", DAY)),
            [
                DriverAvailability("D1", False, Shift.AFTERNOON, ()),
                DriverAvailability("D2", True, Shift.ALL_DAY, ()),
            ],
        )

    def test_근무표_저장은_구간_시작일이_근무일과_다르면_거부하고_아무것도_바꾸지_않는다(
        self,
    ):
        store = JsonStore(self.dir)
        before = run(store.list_availability("AA", DAY))
        # 시작 2027-01-04 23:59:59 KST는 전날, 시작 2027-01-06 00:00 KST는 다음날의 근무
        for start in (
            datetime(2027, 1, 4, 23, 59, 59, tzinfo=KST),
            datetime(2027, 1, 6, 0, 0, tzinfo=KST),
            win(9, 18, OTHER_DAY).start,
        ):
            with self.subTest(start=start):
                window = WorkWindow(start, start + timedelta(hours=1))
                with self.assertRaisesRegex(ValueError, "근무 구간 시작일"):
                    run(
                        store.save_availability(
                            "AA",
                            DAY,
                            [DriverAvailability("D1", True, work_windows=(window,))],
                        )
                    )
                self.assertEqual(run(store.list_availability("AA", DAY)), before)

    def test_근무표_저장은_구간_시작일이_근무일의_한국_날짜면_받는다(self):
        # 시작 2027-01-05 00:00 KST(= 01-04T15:00Z)와 23:30 KST(종료는 다음날 00:30, 자정을 넘음)는 모두 1월 5일의 근무
        store = JsonStore(self.dir)
        windows = (
            WorkWindow(
                datetime(2027, 1, 4, 15, 0, tzinfo=UTC),
                datetime(2027, 1, 5, 1, 0, tzinfo=KST),
            ),
            WorkWindow(
                datetime(2027, 1, 5, 23, 30, tzinfo=KST),
                datetime(2027, 1, 6, 0, 30, tzinfo=KST),
            ),
        )
        run(
            store.save_availability(
                "AA", DAY, [DriverAvailability("D1", True, work_windows=windows)]
            )
        )
        saved = run(store.list_availability("AA", DAY))
        self.assertEqual(saved[0].work_windows, windows)

    def test_근무표_저장은_같은_기사가_두_번이면_거부하고_아무것도_바꾸지_않는다(self):
        store = JsonStore(self.dir)
        before = run(store.list_availability("AA", DAY))
        rows = [
            DriverAvailability("D1", True, work_windows=(win(5, 11),)),
            DriverAvailability("D2", False),
            DriverAvailability("D1", False),
        ]
        with self.assertRaises(ValueError) as caught:
            run(store.save_availability("AA", DAY, rows))
        self.assertEqual(
            str(caught.exception),
            "driver_availability.json 저장 행 driver_id=D1: 같은 기사의 행이 두 번 있습니다",
        )
        self.assertEqual(run(store.list_availability("AA", DAY)), before)

    def test_기사_id가_정수인_파일에_같은_번호의_문자열_id를_등록하면_중복으로_본다(
        self,
    ):
        self.write("drivers.json", [*DRIVERS, {**DRIVERS[0], "id": 3, "name": "기사3"}])
        store = JsonStore(self.dir)
        before = run(store.list_drivers("AA"))
        run(store.add_drivers("AA", [Driver("3", "새이름"), Driver("4", "기사4")]))
        drivers = run(store.list_drivers("AA"))
        self.assertEqual([d.driver_id for d in drivers], ["D1", "D2", "3", "4"])
        self.assertEqual(drivers[:3], before)
        # 같은 id가 한 번 더 들어와도 늘지 않음
        run(store.add_drivers("AA", [Driver("4", "또새이름")]))
        self.assertEqual(len(run(store.list_drivers("AA"))), 4)

    def test_근무표는_그날만_새_내용으로_교체한다(self):
        store = JsonStore(self.dir)
        before = self.snapshot()
        run(
            store.save_availability(
                "AA",
                DAY,
                [
                    DriverAvailability("D2", True, Shift.AFTERNOON, (win(13, 19),)),
                    DriverAvailability("D1", False),
                ],
            )
        )
        self.assertEqual(
            run(store.list_availability("AA", DAY)),
            [
                DriverAvailability("D2", True, Shift.AFTERNOON, (win(13, 19),)),
                DriverAvailability("D1", False, Shift.ALL_DAY, ()),
            ],
        )
        self.assertEqual(
            [r.driver_id for r in run(store.list_availability("AA", OTHER_DAY))],
            ["D2"],
        )
        self.assertEqual(
            [r.driver_id for r in run(store.list_availability("AB", DAY))], ["D9"]
        )
        self.assertEqual(self.snapshot(), before)

    def test_배정은_번호가_같으면_수정하고_아니면_추가한다(self):
        store = JsonStore(self.dir)
        before = self.snapshot()
        done = assignment("A1", "OLD", Leg.RELEASE, AssignmentStatus.RELEASED)
        run(store.save_all("AA", DAY, [done, assignment("A3", "R1")]))
        saved = {a.assignment_id: a for a in run(store.list_by_date("AA", DAY))}
        self.assertEqual(list(saved), ["A1", "A3"])
        self.assertEqual(saved["A1"].status, AssignmentStatus.RELEASED)
        self.assertEqual(saved["A3"].detail.interval.job_key, JobKey("R1", Leg.INTAKE))
        self.assertEqual(
            [a.assignment_id for a in run(store.list_by_date("AB", DAY))], ["A9"]
        )
        self.assertEqual(self.snapshot(), before)

    def test_같은_번호를_다시_저장하면_행을_늘리지_않고_상태만_갱신한다(self):
        store = JsonStore(self.dir)
        before = len(store._assignments)
        run(store.save_all("AA", DAY, [assignment("A3", "R1")]))
        self.assertEqual(len(store._assignments), before + 1)

        done = assignment("A3", "R1", status=AssignmentStatus.COMPLETED)
        run(store.save_all("AA", DAY, [done]))
        self.assertEqual(len(store._assignments), before + 1)
        self.assertEqual([r["id"] for r in store._assignments].count("A3"), 1)
        saved = run(store.list_by_date("AA", DAY))
        self.assertEqual([a.assignment_id for a in saved], ["A1", "A3"])
        self.assertEqual(saved[1].status, AssignmentStatus.COMPLETED)

        run(
            store.save_all(
                "AA", DAY, [assignment("A3", "R1", status=AssignmentStatus.RELEASED)]
            )
        )
        self.assertEqual(len(store._assignments), before + 1)
        saved = {a.assignment_id: a for a in run(store.list_by_date("AA", DAY))}
        self.assertEqual(saved["A3"].status, AssignmentStatus.RELEASED)

    def test_해제되지_않은_같은_작업이_있으면_충돌이고_아무것도_저장하지_않는다(self):
        store = JsonStore(self.dir)
        run(store.save_all("AA", DAY, [assignment("A3", "R1")]))
        with self.assertRaises(AssignmentConflict):
            run(
                store.save_all(
                    "AA", DAY, [assignment("A4", "R2"), assignment("A5", "R1")]
                )
            )
        ids = [a.assignment_id for a in run(store.list_by_date("AA", DAY))]
        self.assertEqual(ids, ["A1", "A3"])

    def test_같은_묶음_안의_같은_작업도_충돌이다(self):
        store = JsonStore(self.dir)
        with self.assertRaises(AssignmentConflict):
            run(
                store.save_all(
                    "AA", DAY, [assignment("A3", "R1"), assignment("A4", "R1")]
                )
            )
        self.assertEqual(
            [a.assignment_id for a in run(store.list_by_date("AA", DAY))], ["A1"]
        )

    def test_해제된_배정이_있으면_같은_작업을_다시_배정할_수_있다(self):
        store = JsonStore(self.dir)
        run(
            store.save_all(
                "AA",
                DAY,
                [assignment("A3", "R1", status=AssignmentStatus.RELEASED)],
            )
        )
        run(store.save_all("AA", DAY, [assignment("A4", "R1", driver_id="D2")]))
        saved = {a.assignment_id: a for a in run(store.list_by_date("AA", DAY))}
        self.assertEqual(saved["A3"].status, AssignmentStatus.RELEASED)
        self.assertEqual(saved["A4"].detail.driver_id, "D2")

    def test_작업이_같아도_입고와_출고는_다른_작업이다(self):
        store = JsonStore(self.dir)
        run(
            store.save_all(
                "AA",
                DAY,
                [
                    assignment("A3", "R1", Leg.INTAKE),
                    assignment("A4", "R1", Leg.RELEASE),
                ],
            )
        )
        self.assertEqual(len(run(store.list_by_date("AA", DAY))), 3)

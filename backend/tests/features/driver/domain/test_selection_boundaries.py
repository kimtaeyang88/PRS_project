"""선별 경계값 확인 (손계산 기준값, 구간은 시작 이상 종료 미만).

날짜 2027-01-05(KST), 가맹점 CO1. 입고 T1은 약속 25분 전에 출발하고 점유 50분,
같은 터미널 간격은 10분이다. 그래서 "출발 d"인 입고 작업은 약속 시각을 d + 25분으로 만든다.

1. 근무 구간 경계: 출발이 구간 start / end / end 직전(1µs 전)일 때
2. 병합한 구간(09~12 + 12~18)의 11:59 / 12:00 / 17:59 / 18:00
3. 자정을 넘는 구간(23:30~다음 날 00:30)의 시작과 다음 날 00:10 출발
4. 시간대가 다른(+00:00) 입력의 한국 날짜 경계와 근무 시간대(shift) 경계
5. 근무 구간이 없는 근무표(공통 근무표 / 구간이 빈 근무표 / 구간 속성이 None인 근무표)는 모두 shift로 같게 판정
6. 전날 / 다음날 저장된 자정 넘는 확정 일정과 당일 00:20 작업의 간격 경계
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from typing import ClassVar
from unittest import TestCase

from features.driver.application.selection.handoff import SelectionRequest
from features.driver.application.selection.select_service import run_selection
from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import (
    ConfirmedAssignment,
    Driver,
    DriverAvailability,
)
from features.driver.domain.enums import AssignmentStatus, Leg, Shift, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.selection.availability import (
    Agent2Availability,
    WorkWindow,
    merge_windows,
    validate_work_date,
)
from features.driver.domain.service.selection import select_candidates

KST = timezone(timedelta(hours=9))
DAY = date(2027, 1, 5)
PREV_DAY = date(2027, 1, 4)
NEXT_DAY = date(2027, 1, 6)
MICRO = timedelta(microseconds=1)


def at(hour: int, minute: int = 0, day: int = 5) -> datetime:
    return datetime(2027, 1, day, hour, minute, tzinfo=KST)


def intake_departing(departure: datetime) -> DriverJob:
    """출발 시각이 departure인 입고 T1 작업 (약속은 25분 뒤)"""
    return DriverJob("R1", Leg.INTAKE, Terminal.T1, departure + timedelta(minutes=25))


def ids(job: DriverJob, drivers, confirmed=()) -> tuple[str, ...]:
    result = select_candidates([job], drivers, PlanningRules(), confirmed)
    return result.candidates[0].driver_ids


def worker(*windows: WorkWindow) -> list[Agent2Availability]:
    return [Agent2Availability("D1", True, Shift.ALL_DAY, tuple(windows))]


class WindowEdgeTest(TestCase):
    def check(self, drivers, cases):
        for departure, expected in cases:
            with self.subTest(departure=departure.isoformat()):
                self.assertEqual(ids(intake_departing(departure), drivers), expected)

    def test_출발이_구간_시작_이상_종료_미만일_때만_가능하다(self):
        # 구간 09:00~12:00
        drivers = worker(WorkWindow(at(9), at(12)))
        self.check(
            drivers,
            [
                (at(9) - MICRO, ()),  # 시작 직전
                (at(9), ("D1",)),  # 시작은 포함
                (at(12) - MICRO, ("D1",)),  # 종료 직전
                (at(12), ()),  # 종료는 제외
            ],
        )

    def test_09_12와_12_18을_병합하면_12시도_가능하고_18시는_불가다(self):
        windows = merge_windows([WorkWindow(at(9), at(12)), WorkWindow(at(12), at(18))])
        self.assertEqual(windows, (WorkWindow(at(9), at(18)),))
        self.check(
            worker(*windows),
            [
                (at(8, 59), ()),
                (at(11, 59), ("D1",)),
                (at(12), ("D1",)),
                (at(17, 59), ("D1",)),
                (at(18), ()),
            ],
        )

    def test_떨어진_구간_사이는_불가다(self):
        # 구간 09~12, 13~18
        drivers = worker(WorkWindow(at(9), at(12)), WorkWindow(at(13), at(18)))
        self.check(
            drivers,
            [
                (at(12), ()),
                (at(13) - MICRO, ()),
                (at(13), ("D1",)),
                (at(18) - MICRO, ("D1",)),
            ],
        )

    def test_자정을_넘는_구간은_시작과_다음_날_새벽_출발이_가능하다(self):
        # 구간 01-05 23:30 ~ 01-06 00:30
        drivers = worker(WorkWindow(at(23, 30), at(0, 30, day=6)))
        self.check(
            drivers,
            [
                (at(23, 30) - MICRO, ()),
                (at(23, 30), ("D1",)),
                (at(0, 10, day=6), ("D1",)),
                (at(0, 30, day=6) - MICRO, ("D1",)),
                (at(0, 30, day=6), ()),
            ],
        )

    def test_구간과_작업_시각의_시간대가_달라도_같은_순간으로_판정한다(self):
        # 구간 2027-01-05T00:00Z ~ 03:00Z = 한국 09:00 ~ 12:00
        drivers = worker(
            WorkWindow(
                datetime(2027, 1, 5, 0, 0, tzinfo=UTC),
                datetime(2027, 1, 5, 3, 0, tzinfo=UTC),
            )
        )
        in_utc = lambda h, m=0: datetime(2027, 1, 5, h, m, tzinfo=UTC)  # noqa: E731
        self.check(
            drivers,
            [
                (in_utc(0), ("D1",)),  # 한국 09:00
                (in_utc(3) - MICRO, ("D1",)),
                (in_utc(3), ()),  # 한국 12:00
                (at(9), ("D1",)),  # 한국 시간으로 준 같은 순간
                (at(12), ()),
            ],
        )


@dataclass(frozen=True)
class NoWindowsAttribute(DriverAvailability):
    """work_windows 속성이 None인 근무표 (속성 없는 공통 근무표와 같게 다뤄져야 함)"""

    work_windows: object = None


class ShiftPathTest(TestCase):
    """근무 구간이 없으면 근무 시간대(shift)로 판정 (한국 12:00 이전은 오전, 이후는 오후)"""

    KINDS: ClassVar[dict] = {
        "공통 근무표": lambda shift: DriverAvailability("D1", True, shift),
        "구간이 빈 근무표": lambda shift: Agent2Availability("D1", True, shift),
        "구간 속성이 None": lambda shift: NoWindowsAttribute("D1", True, shift),
    }

    def test_출발_시각별_오전_오후_종일_기사_손계산_표와_같다(self):
        # 한국 시간 출발: 00:00 / 04:59 / 11:59:59.999999 / 12:00 / 23:59
        # 오전 기사는 12:00 전(앞의 세 시각), 오후 기사는 12:00 이후(뒤의 두 시각), 종일 기사는 모두 가능
        table = [
            (at(0), {Shift.MORNING: True, Shift.AFTERNOON: False}),
            (at(4, 59), {Shift.MORNING: True, Shift.AFTERNOON: False}),
            (at(12) - MICRO, {Shift.MORNING: True, Shift.AFTERNOON: False}),
            (at(12), {Shift.MORNING: False, Shift.AFTERNOON: True}),
            (at(23, 59), {Shift.MORNING: False, Shift.AFTERNOON: True}),
        ]
        for kind, make in self.KINDS.items():
            for departure, expected in table:
                for shift, possible in {**expected, Shift.ALL_DAY: True}.items():
                    with self.subTest(
                        kind=kind, departure=departure.isoformat(), shift=shift.value
                    ):
                        got = ids(intake_departing(departure), [make(shift)])
                        self.assertEqual(got, ("D1",) if possible else ())

    def test_시간대가_다른_출발도_한국_12시를_경계로_나눈다(self):
        # 2027-01-05T02:59:59.999999Z = 한국 11:59:59.999999(오전), 03:00Z = 한국 12:00(오후)
        before = datetime(2027, 1, 5, 3, 0, tzinfo=UTC) - MICRO
        after = datetime(2027, 1, 5, 3, 0, tzinfo=UTC)
        for kind, make in self.KINDS.items():
            with self.subTest(kind=kind):
                morning, afternoon = make(Shift.MORNING), make(Shift.AFTERNOON)
                self.assertEqual(ids(intake_departing(before), [morning]), ("D1",))
                self.assertEqual(ids(intake_departing(before), [afternoon]), ())
                self.assertEqual(ids(intake_departing(after), [morning]), ())
                self.assertEqual(ids(intake_departing(after), [afternoon]), ("D1",))

    def test_결근이거나_제외한_기사는_어떤_종류여도_후보가_아니다(self):
        job = intake_departing(at(9))
        for kind, make in self.KINDS.items():
            with self.subTest(kind=kind):
                present = make(Shift.ALL_DAY)
                absent = DriverAvailability("D1", False, Shift.ALL_DAY)
                self.assertEqual(ids(job, [absent]), ())
                result = select_candidates(
                    [job], [present], PlanningRules(), (), {"D1"}
                )
                self.assertEqual(result.candidates[0].driver_ids, ())
                self.assertEqual(result.available_count, 0)


class WorkDateKstBoundaryTest(TestCase):
    """+00:00 입력은 구간 시작의 한국 날짜로 근무일을 판단한다 (한국 날짜는 UTC 15:00에 바뀜)"""

    def start_at(self, day: int, hour: int, minute: int = 0, second: int = 0):
        start = datetime(2027, 1, day, hour, minute, second, tzinfo=UTC)
        return [WorkWindow(start, start + timedelta(hours=1))]

    def test_UTC_시작이_한국_날짜_경계_전후일_때_근무일을_가른다(self):
        # 01-04T14:59:59Z = 한국 01-04 23:59:59 → 01-04의 근무
        # 01-04T15:00:00Z = 한국 01-05 00:00:00 → 01-05의 근무
        # 01-05T14:59:59Z = 한국 01-05 23:59:59 → 01-05의 근무
        # 01-05T15:00:00Z = 한국 01-06 00:00:00 → 01-06의 근무
        cases = [
            (self.start_at(4, 14, 59, 59), PREV_DAY, DAY),
            (self.start_at(4, 15), DAY, PREV_DAY),
            (self.start_at(5, 14, 59, 59), DAY, NEXT_DAY),
            (self.start_at(5, 15), NEXT_DAY, DAY),
        ]
        for windows, ok_day, bad_day in cases:
            with self.subTest(start=windows[0].start.isoformat()):
                validate_work_date(windows, ok_day)
                with self.assertRaises(ValueError):
                    validate_work_date(windows, bad_day)


class FakeDrivers:
    def __init__(self, availability):
        self._availability = availability

    async def list_drivers(self, company_id):
        return [Driver(d.driver_id, "이름") for d in self._availability]

    async def add_drivers(self, company_id, drivers):
        raise NotImplementedError

    async def list_availability(self, company_id, work_date):
        return list(self._availability)

    async def save_availability(self, company_id, work_date, availability):
        raise NotImplementedError


class FakeAssignmentsByDate:
    def __init__(self, by_date):
        self._by_date = by_date

    async def list_by_date(self, company_id, work_date):
        return list(self._by_date.get(work_date, []))

    async def save_all(self, company_id, work_date, assignments):
        raise NotImplementedError


class FakeJobs:
    def __init__(self, jobs):
        self._jobs = jobs

    async def list_jobs(self, company_id, work_date):
        return list(self._jobs)


def saved(assignment_id, driver_id, start, end) -> Assignment:
    interval = BusyInterval(JobKey(f"OLD-{assignment_id}", Leg.RELEASE), start, end)
    detail = ConfirmedAssignment(driver_id, Terminal.T1, interval)
    return Assignment(assignment_id, detail, "M1", AssignmentStatus.PENDING)


class OvernightConfirmedTest(TestCase):
    """자정을 넘는 확정 일정은 저장된 날짜(전날 / 다음날)가 달라도 선별에 반영된다"""

    def select(self, job, by_date):
        drivers = [DriverAvailability(d, True) for d in ("D1", "D2", "D3")]
        handoff = asyncio.run(
            run_selection(
                SelectionRequest("CO1", DAY),
                FakeDrivers(drivers),
                FakeAssignmentsByDate(by_date),
                FakeJobs([job]),
            )
        )
        self.assertTrue(handoff.ok)
        return handoff.candidates[0].driver_ids

    def test_전날_23시_40분부터_00시_30분_확정이_당일_00시_20분_작업을_막는다(self):
        # 당일 00:20 입고 T1 → 출발 전날 23:55, 점유 23:55~00:45
        # D1: 전날 배정 23:40~00:30과 겹침 → 불가
        # D2: 전날 배정 23:10~23:45, 23:45+10분 = 23:55 <= 출발 23:55 → 가능 (간격 딱 맞음)
        # D3: 배정 없음 → 가능
        job = DriverJob("R1", Leg.INTAKE, Terminal.T1, at(0, 20))
        by_date = {
            PREV_DAY: [
                saved("A1", "D1", at(23, 40, day=4), at(0, 30)),
                saved("A2", "D2", at(23, 10, day=4), at(23, 45, day=4)),
            ]
        }
        self.assertEqual(self.select(job, by_date), ("D2", "D3"))

    def test_전날_배정_종료가_1분_늦으면_간격이_모자라_불가다(self):
        # D2의 전날 배정이 23:46에 끝나면 23:46+10분 = 23:56 > 출발 23:55
        job = DriverJob("R1", Leg.INTAKE, Terminal.T1, at(0, 20))
        by_date = {PREV_DAY: [saved("A2", "D2", at(23, 10, day=4), at(23, 46, day=4))]}
        self.assertEqual(self.select(job, by_date), ("D1", "D3"))

    def test_다음날_저장된_00시_05분_시작_확정은_당일_23시_30분_작업_뒤_간격이_맞아야_한다(
        self,
    ):
        # 당일 23:30 입고 T1 → 출발 23:05, 점유 23:05~23:55
        # D1: 다음날 배정 00:05 시작 → 23:55+10분 = 00:05 <= 00:05 가능 (간격 딱 맞음)
        # D2: 다음날 배정 00:04 시작 → 00:05 > 00:04 불가
        # D3: 배정 없음 → 가능
        job = DriverJob("R1", Leg.INTAKE, Terminal.T1, at(23, 30))
        by_date = {
            NEXT_DAY: [
                saved("A1", "D1", at(0, 5, day=6), at(1, 0, day=6)),
                saved("A2", "D2", at(0, 4, day=6), at(1, 0, day=6)),
            ]
        }
        self.assertEqual(self.select(job, by_date), ("D1", "D3"))

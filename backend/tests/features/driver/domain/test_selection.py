from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.driver import ConfirmedAssignment, DriverAvailability
from features.driver.domain.enums import Handover, Leg, Shift, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.selection import (
    available_intervals,
    select_candidates,
)

KST = timezone(timedelta(hours=9))


def at(hour, minute=0):
    return datetime(2026, 12, 28, hour, minute, tzinfo=KST)


def intake(rid, when, terminal=Terminal.T1, handover=Handover.FACE_TO_FACE):
    return DriverJob(rid, Leg.INTAKE, terminal, when, handover)


@dataclass(frozen=True)
class Window:
    """근무 구간 (공통 테스트가 가능 기사 선별 코드를 가져오지 않도록 모양만 같은 객체)"""

    start: datetime
    end: datetime


@dataclass(frozen=True)
class Roster(DriverAvailability):
    """근무 구간이 붙은 근무표 (공통 DriverAvailability를 확장한 테스트용 객체)"""

    work_windows: tuple[Window, ...] = ()


def busy(driver_id, start, end, terminal=Terminal.T1):
    interval = BusyInterval(JobKey("OLD", Leg.INTAKE), start, end)
    return ConfirmedAssignment(driver_id, terminal, interval)


class SelectionTest(TestCase):
    def setUp(self):
        self.rules = PlanningRules()
        self.driver = DriverAvailability("D1", True)

    def ids(self, job, drivers, **kwargs):
        result = select_candidates([job], drivers, self.rules, **kwargs)
        return result.candidates[0].driver_ids

    def test_absent_and_excluded_drivers_are_removed(self):
        drivers = [
            self.driver,
            DriverAvailability("D2", False),
            DriverAvailability("D3", True),
        ]
        result = select_candidates(
            [intake("A", at(9))], drivers, self.rules, excluded_driver_ids={"D3"}
        )
        self.assertEqual(result.candidates[0].driver_ids, ("D1",))
        self.assertEqual(result.available_count, 1)

    def test_shift_uses_departure_time(self):
        drivers = [
            DriverAvailability("AM", True, Shift.MORNING),
            DriverAvailability("PM", True, Shift.AFTERNOON),
        ]
        # 12:20 약속은 11:55, 12:25 약속은 12:00에 출발한다.
        self.assertEqual(self.ids(intake("A", at(12, 20)), drivers), ("AM",))
        self.assertEqual(self.ids(intake("A", at(12, 25)), drivers), ("PM",))

    def test_shift_uses_korean_time(self):
        drivers = [
            DriverAvailability("AM", True, Shift.MORNING),
            DriverAvailability("PM", True, Shift.AFTERNOON),
        ]
        # 같은 시각을 UTC로 전달해도 한국 시간으로 오전 / 오후를 판단한다.
        for when, expected in ((at(9), ("AM",)), (at(15), ("PM",))):
            with self.subTest(when=when):
                job = intake("A", when.astimezone(UTC))
                self.assertEqual(self.ids(job, drivers), expected)

    def test_gap_after_confirmed_job(self):
        confirmed = [busy("D1", at(8), at(9))]
        # 9:35 약속은 9:10에 출발해 여유 10분을 채운다.
        for when, expected in ((at(9, 35), ("D1",)), (at(9, 30), ())):
            with self.subTest(when=when):
                job = intake("A", when)
                self.assertEqual(
                    self.ids(job, [self.driver], confirmed=confirmed), expected
                )

    def test_gap_before_confirmed_job(self):
        # 9:00 약속은 9:25에 복귀한다.
        job = intake("A", at(9))
        for start, expected in ((at(9, 35), ("D1",)), (at(9, 30), ())):
            with self.subTest(start=start):
                confirmed = [busy("D1", start, at(11))]
                self.assertEqual(
                    self.ids(job, [self.driver], confirmed=confirmed), expected
                )

    def test_terminal_change_needs_more_gap(self):
        confirmed = [busy("D1", at(8), at(9), Terminal.T2)]
        for when, expected in ((at(9, 45), ("D1",)), (at(9, 40), ())):
            with self.subTest(when=when):
                job = intake("A", when)
                self.assertEqual(
                    self.ids(job, [self.driver], confirmed=confirmed), expected
                )

    def test_contactless_intake_can_wait(self):
        job = intake("A", at(9), handover=Handover.CONTACTLESS)
        drivers = [self.driver, DriverAvailability("PM", True, Shift.AFTERNOON)]
        confirmed = [busy("D1", at(8), at(11))]
        self.assertEqual(self.ids(job, drivers, confirmed=confirmed), ("D1", "PM"))

    def test_jobs_without_driver_are_reported(self):
        jobs = [intake("A", at(9)), intake("B", at(15))]
        drivers = [DriverAvailability("AM", True, Shift.MORNING)]
        result = select_candidates(jobs, drivers, self.rules)
        self.assertEqual(result.unassignable_keys, (JobKey("B", Leg.INTAKE),))


class WorkWindowSelectionTest(TestCase):
    """근무 구간이 있으면 출발 시각이 구간(시작 이상 종료 미만)에 드는지로 판정"""

    def setUp(self):
        self.rules = PlanningRules()

    def ids(self, job, drivers, **kwargs):
        result = select_candidates([job], drivers, self.rules, **kwargs)
        return result.candidates[0].driver_ids

    def roster(self, driver_id, *windows, shift=Shift.ALL_DAY):
        return Roster(driver_id, True, shift, tuple(Window(*w) for w in windows))

    def test_window_start_is_included_and_end_is_excluded(self):
        # 입고 T1은 약속 25분 전에 출발한다. 9:25 약속은 9:00 출발이다.
        job = intake("A", at(9, 25))
        starts_now = self.roster("D1", (at(9), at(12)))
        ends_now = self.roster("D2", (at(6), at(9)))
        self.assertEqual(self.ids(job, [starts_now, ends_now]), ("D1",))

    def test_return_time_is_not_checked(self):
        # 9:00 출발, 9:50 복귀인데 구간은 9:10에 끝난다.
        job = intake("A", at(9, 25))
        driver = self.roster("D1", (at(6), at(9, 10)))
        self.assertEqual(self.ids(job, [driver]), ("D1",))

    def test_gap_between_split_windows_is_not_available(self):
        driver = self.roster("D1", (at(5), at(9)), (at(13), at(19)))
        cases = (
            (at(9, 24), ("D1",)),  # 8:59 출발
            (at(9, 25), ()),  # 9:00 출발
            (at(10, 25), ()),  # 10:00 출발
            (at(13, 24), ()),  # 12:59 출발
            (at(13, 25), ("D1",)),  # 13:00 출발
        )
        for when, expected in cases:
            with self.subTest(when=when):
                self.assertEqual(self.ids(intake("A", when), [driver]), expected)

    def test_window_can_cross_midnight(self):
        night = (at(22), at(2) + timedelta(days=1))
        driver = self.roster("D1", night)
        cases = (
            (at(23, 55), ("D1",)),  # 23:30 출발
            (at(1, 55) + timedelta(days=1), ("D1",)),  # 다음 날 1:30 출발
            (at(2, 25) + timedelta(days=1), ()),  # 다음 날 2:00 출발은 구간 끝
            (at(22, 20), ()),  # 21:55 출발은 구간 시작 전
        )
        for when, expected in cases:
            with self.subTest(when=when):
                self.assertEqual(self.ids(intake("A", when), [driver]), expected)

    def test_windows_replace_shift(self):
        # 오전 기사로 적혀 있어도 근무 구간이 13~19시면 구간만 본다.
        driver = self.roster("D1", (at(13), at(19)), shift=Shift.MORNING)
        self.assertEqual(self.ids(intake("A", at(14, 25)), [driver]), ("D1",))
        self.assertEqual(self.ids(intake("A", at(9, 25)), [driver]), ())

    def test_without_windows_shift_is_used(self):
        drivers = [
            Roster("AM", True, Shift.MORNING),  # 구간 속성은 있으나 비어 있음
            Roster("PM", True, Shift.AFTERNOON),
            DriverAvailability("ALL", True),  # 구간 속성이 아예 없음
        ]
        # 5:00 이전 출발도 구간이 없으면 12:00 분할과 종일 규칙으로 판정한다.
        self.assertEqual(self.ids(intake("A", at(4, 30)), drivers), ("AM", "ALL"))
        self.assertEqual(self.ids(intake("A", at(15)), drivers), ("PM", "ALL"))

    def test_driver_with_and_without_windows_are_judged_separately(self):
        drivers = [
            self.roster("W", (at(13), at(19))),
            DriverAvailability("S", True, Shift.MORNING),
        ]
        self.assertEqual(self.ids(intake("A", at(9, 25)), drivers), ("S",))
        self.assertEqual(self.ids(intake("A", at(14, 25)), drivers), ("W",))

    def test_contactless_intake_uses_later_option_inside_window(self):
        # 첫 후보는 8:35 출발이라 구간(9:00~10:00) 밖이지만 5분씩 미룬 9:00 후보가 안에 든다.
        job = intake("A", at(9), handover=Handover.CONTACTLESS)
        driver = self.roster("D1", (at(9), at(10)))
        options = available_intervals(
            job, Shift.ALL_DAY, [], self.rules, driver.work_windows
        )
        self.assertEqual(options[0].start, at(9))
        self.assertEqual(self.ids(job, [driver]), ("D1",))

    def test_contactless_intake_without_option_inside_window_is_rejected(self):
        # 후보 출발은 8:35부터 18:10까지라 5시 이전 구간에는 들지 않는다.
        job = intake("A", at(9), handover=Handover.CONTACTLESS)
        driver = self.roster("D1", (at(5), at(8, 30)))
        self.assertEqual(self.ids(job, [driver]), ())

    def test_confirmed_gap_still_applies_inside_window(self):
        driver = self.roster("D1", (at(5), at(19)))
        confirmed = [busy("D1", at(8), at(9))]
        self.assertEqual(
            self.ids(intake("A", at(9, 35)), [driver], confirmed=confirmed), ("D1",)
        )
        self.assertEqual(
            self.ids(intake("A", at(9, 30)), [driver], confirmed=confirmed), ()
        )

    def test_utc_departure_gives_same_result_as_korean_time(self):
        driver = self.roster("D1", (at(13), at(19)))
        for when, expected in ((at(14, 25), ("D1",)), (at(9, 25), ())):
            with self.subTest(when=when):
                job = intake("A", when.astimezone(UTC))
                self.assertEqual(self.ids(job, [driver]), expected)

    def test_window_written_in_utc_is_compared_by_instant(self):
        # KST 13:00~19:00을 UTC로 적은 구간
        driver = self.roster("D1", (at(13).astimezone(UTC), at(19).astimezone(UTC)))
        self.assertEqual(self.ids(intake("A", at(13, 25)), [driver]), ("D1",))
        self.assertEqual(self.ids(intake("A", at(13, 24)), [driver]), ())

from datetime import UTC, datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.driver import (
    ConfirmedAssignment,
    DriverAvailability,
    WorkWindow,
)
from features.driver.domain.enums import Handover, Leg, Shift, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.selection import (
    available_intervals,
    select_candidates,
)

KST = timezone(timedelta(hours=9))

# 기준값(현장 이동 시간, 평소 도로, 셔틀): 입고 T1은 약속 30분 전에 출발해 약속 20분 뒤에 복귀한다(전체 50분).
# 근무 판정은 출발부터 복귀까지가 근무 구간 하나 안에 모두 들어야 한다(복귀가 구간 끝과 같아도 됨).


def at(hour, minute=0):
    return datetime(2026, 12, 28, hour, minute, tzinfo=KST)


def intake(rid, when, terminal=Terminal.T1, handover=Handover.FACE_TO_FACE):
    return DriverJob(rid, Leg.INTAKE, terminal, when, handover)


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

    def test_shift_needs_the_whole_trip_inside(self):
        drivers = [
            DriverAvailability("AM", True, Shift.MORNING),
            DriverAvailability("PM", True, Shift.AFTERNOON),
        ]
        # 오전은 05~12시, 오후는 12~19시. 약속 20분 뒤에 복귀하고 30분 전에 출발한다.
        cases = (
            (at(11, 40), ("AM",)),  # 11:10 출발, 12:00 복귀 (복귀가 구간 끝과 같음)
            (
                at(11, 41),
                (),
            ),  # 12:01 복귀라 오전 구간을 넘음, 11:11 출발이라 오후도 아님
            (at(12, 29), ()),  # 11:59 출발이라 오후 구간 시작 전
            (at(12, 30), ("PM",)),  # 12:00 출발
        )
        for when, expected in cases:
            with self.subTest(when=when):
                self.assertEqual(self.ids(intake("A", when), drivers), expected)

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
        # 9:40 약속은 9:10에 출발해 앞 일정 종료(9:00) 뒤 여유 10분을 채운다.
        for when, expected in ((at(9, 40), ("D1",)), (at(9, 35), ())):
            with self.subTest(when=when):
                job = intake("A", when)
                self.assertEqual(
                    self.ids(job, [self.driver], confirmed=confirmed), expected
                )

    def test_gap_before_confirmed_job(self):
        # 9:00 약속은 8:30에 출발해 9:20에 복귀한다. 뒤 일정은 복귀 10분 뒤인 9:30 이후여야 한다.
        job = intake("A", at(9))
        for start, expected in ((at(9, 30), ("D1",)), (at(9, 29), ())):
            with self.subTest(start=start):
                confirmed = [busy("D1", start, at(11))]
                self.assertEqual(
                    self.ids(job, [self.driver], confirmed=confirmed), expected
                )

    def test_terminal_change_needs_more_gap(self):
        # 터미널이 바뀌면 여유가 20분(10분 + 이동 10분)이라 9:20 출발, 9:50 약속부터 가능하다.
        confirmed = [busy("D1", at(8), at(9), Terminal.T2)]
        for when, expected in ((at(9, 50), ("D1",)), (at(9, 45), ())):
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
    """근무 구간이 있으면 출발부터 복귀까지가 구간 하나 안에 모두 드는지로 판정"""

    def setUp(self):
        self.rules = PlanningRules()

    def ids(self, job, drivers, **kwargs):
        result = select_candidates([job], drivers, self.rules, **kwargs)
        return result.candidates[0].driver_ids

    def roster(self, driver_id, *windows, shift=Shift.ALL_DAY):
        return DriverAvailability(
            driver_id, True, shift, tuple(WorkWindow(*w) for w in windows)
        )

    def test_trip_must_fit_between_window_start_and_end(self):
        # 9:30 약속은 9:00에 출발해 9:50에 복귀한다.
        job = intake("A", at(9, 30))
        starts_now = self.roster("D1", (at(9), at(12)))
        ends_with_return = self.roster(
            "D2", (at(6), at(9, 50))
        )  # 복귀가 구간 끝과 같음
        ends_early = self.roster("D3", (at(6), at(9, 49)))  # 1분 모자람
        starts_late = self.roster("D4", (at(9, 1), at(12)))  # 출발이 1분 이름
        self.assertEqual(
            self.ids(job, [starts_now, ends_with_return, ends_early, starts_late]),
            ("D1", "D2"),
        )

    def test_return_time_must_be_inside_window(self):
        # 9:00 출발, 9:50 복귀인데 구간은 9:10에 끝난다.
        job = intake("A", at(9, 30))
        driver = self.roster("D1", (at(6), at(9, 10)))
        self.assertEqual(self.ids(job, [driver]), ())

    def test_gap_between_split_windows_is_not_available(self):
        driver = self.roster("D1", (at(5), at(9)), (at(13), at(19)))
        cases = (
            (at(8, 40), ("D1",)),  # 8:10 출발, 9:00 복귀 (첫 구간 끝)
            (at(8, 41), ()),  # 9:01 복귀
            (at(9), ()),  # 8:30 출발, 9:20 복귀: 두 구간 사이를 가로지름
            (at(10, 25), ()),  # 9:55 출발
            (at(13, 29), ()),  # 12:59 출발
            (at(13, 30), ("D1",)),  # 13:00 출발
        )
        for when, expected in cases:
            with self.subTest(when=when):
                self.assertEqual(self.ids(intake("A", when), [driver]), expected)

    def test_window_can_cross_midnight(self):
        night = (at(22), at(2) + timedelta(days=1))
        driver = self.roster("D1", night)
        cases = (
            (at(23, 55), ("D1",)),  # 23:25 출발, 다음 날 0:15 복귀
            (
                at(1, 40) + timedelta(days=1),
                ("D1",),
            ),  # 다음 날 1:10 출발, 2:00 복귀(구간 끝)
            (at(1, 41) + timedelta(days=1), ()),  # 2:01 복귀
            (at(22, 29), ()),  # 21:59 출발은 구간 시작 전
            (at(22, 30), ("D1",)),  # 22:00 출발
        )
        for when, expected in cases:
            with self.subTest(when=when):
                self.assertEqual(self.ids(intake("A", when), [driver]), expected)

    def test_windows_replace_shift(self):
        # 오전 기사로 적혀 있어도 근무 구간이 13~19시면 구간만 본다.
        driver = self.roster("D1", (at(13), at(19)), shift=Shift.MORNING)
        self.assertEqual(self.ids(intake("A", at(14, 25)), [driver]), ("D1",))
        self.assertEqual(self.ids(intake("A", at(9, 25)), [driver]), ())

    def test_without_windows_shift_standard_hours_are_used(self):
        drivers = [
            DriverAvailability(
                "AM", True, Shift.MORNING
            ),  # 구간이 비어 있음 -> 05~12시
            DriverAvailability("PM", True, Shift.AFTERNOON),  # 12~19시
            DriverAvailability("ALL", True),  # 05~19시
        ]
        cases = (
            (at(4, 30), ()),  # 4:00 출발은 모두 05시 전
            (at(5, 30), ("AM", "ALL")),  # 5:00 출발
            (at(11, 40), ("AM", "ALL")),  # 12:00 복귀
            (at(11, 41), ("ALL",)),  # 오전은 12:01 복귀, 오후는 11:11 출발이라 안 됨
            (at(15), ("PM", "ALL")),
            (at(18, 40), ("PM", "ALL")),  # 18:10 출발, 19:00 복귀
            (at(18, 41), ()),  # 19:01 복귀
        )
        for when, expected in cases:
            with self.subTest(when=when):
                self.assertEqual(self.ids(intake("A", when), drivers), expected)

    def test_driver_with_and_without_windows_are_judged_separately(self):
        drivers = [
            self.roster("W", (at(13), at(19))),
            DriverAvailability("S", True, Shift.MORNING),
        ]
        self.assertEqual(self.ids(intake("A", at(9, 25)), drivers), ("S",))
        self.assertEqual(self.ids(intake("A", at(14, 25)), drivers), ("W",))

    def test_contactless_intake_uses_later_option_inside_window(self):
        # 첫 후보는 8:30 출발이라 구간(9:00~10:00) 밖이다. 출발 9:00~9:10(복귀 9:50~10:00)인 후보 3개가 안에 든다.
        job = intake("A", at(9), handover=Handover.CONTACTLESS)
        driver = self.roster("D1", (at(9), at(10)))
        options = available_intervals(job, driver, [], self.rules)
        self.assertEqual([o.start for o in options], [at(9), at(9, 5), at(9, 10)])
        self.assertEqual(self.ids(job, [driver]), ("D1",))

    def test_contactless_intake_without_option_inside_window_is_rejected(self):
        # 후보 출발은 8:30부터 18:10까지라 8:30 이전에 끝나는 구간에는 들지 않는다.
        job = intake("A", at(9), handover=Handover.CONTACTLESS)
        driver = self.roster("D1", (at(5), at(8, 30)))
        self.assertEqual(self.ids(job, [driver]), ())

    def test_confirmed_gap_still_applies_inside_window(self):
        driver = self.roster("D1", (at(5), at(19)))
        confirmed = [busy("D1", at(8), at(9))]
        self.assertEqual(
            self.ids(intake("A", at(9, 40)), [driver], confirmed=confirmed), ("D1",)
        )
        self.assertEqual(
            self.ids(intake("A", at(9, 35)), [driver], confirmed=confirmed), ()
        )

    def test_utc_departure_gives_same_result_as_korean_time(self):
        driver = self.roster("D1", (at(13), at(19)))
        for when, expected in ((at(14, 25), ("D1",)), (at(9, 25), ())):
            with self.subTest(when=when):
                job = intake("A", when.astimezone(UTC))
                self.assertEqual(self.ids(job, [driver]), expected)

    def test_window_written_in_utc_is_compared_by_instant(self):
        # KST 13:00~19:00을 UTC로 적은 구간. 13:30 약속은 13:00에 출발한다.
        driver = self.roster("D1", (at(13).astimezone(UTC), at(19).astimezone(UTC)))
        self.assertEqual(self.ids(intake("A", at(13, 30)), [driver]), ("D1",))
        self.assertEqual(self.ids(intake("A", at(13, 29)), [driver]), ())

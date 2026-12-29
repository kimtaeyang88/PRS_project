from datetime import UTC, datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.enums import Handover, Leg, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.headcount import count_shortage, forecast_headcount
from features.driver.domain.service.schedule import (
    build_intervals,
    possible_intervals,
)

KST = timezone(timedelta(hours=9))


def at(hour, minute=0):
    return datetime(2026, 12, 28, hour, minute, tzinfo=KST)


def job(rid, when, leg=Leg.INTAKE, terminal=Terminal.T1, contactless=False):
    handover = Handover.CONTACTLESS if contactless else Handover.FACE_TO_FACE
    return DriverJob(rid, leg, terminal, when, handover)


class HeadcountTest(TestCase):
    def setUp(self):
        self.rules = PlanningRules()

    def test_no_reservations(self):
        result = forecast_headcount([], self.rules)
        self.assertEqual((result.need_min, result.need_max), (0, 0))
        self.assertIsNone(result.peak_at)

    def test_overlapping_jobs_need_more_drivers(self):
        jobs = [job("A", at(9)), job("B", at(9, 10)), job("C", at(12))]
        result = forecast_headcount(jobs, self.rules)
        self.assertEqual(result.need_min, 2)
        self.assertEqual(result.peak_at, at(8, 45))

    def test_departs_early_to_arrive_on_time(self):
        jobs = [job("A", at(9)), job("B", at(9), terminal=Terminal.T2)]
        starts = {
            i.job_key.reservation_id: (i.start, i.end)
            for i in build_intervals(jobs, self.rules)
        }
        self.assertEqual(starts["A"], (at(8, 35), at(9, 25)))
        self.assertEqual(starts["B"], (at(8, 25), at(9, 35)))

    def test_back_to_back_only_raises_max(self):
        # 9:50 건은 앞 기사가 복귀하는 9:25에 출발하므로 앞 건과 맞닿지만 겹치지 않는다.
        result = forecast_headcount([job("A", at(9)), job("B", at(9, 50))], self.rules)
        self.assertEqual((result.need_min, result.need_max), (1, 2))

    def test_max_includes_full_lot_and_gap_buffers(self):
        # 앞 건은 9:25에 끝난다. 만차 10분 + 연속 10분 여유 안에 출발하면 1명 더 필요하다.
        for when, expected in ((at(10, 5), 2), (at(10, 10), 1)):
            with self.subTest(when=when):
                jobs = [job("A", at(9)), job("B", when)]
                result = forecast_headcount(jobs, self.rules)
                self.assertEqual(result.need_max, expected)

    def test_terminal_changes_duration(self):
        # T2 입고는 편도 35분이라 같은 간격에서도 겹친다.
        jobs = [
            job("A", at(9), terminal=Terminal.T2),
            job("B", at(9, 50), terminal=Terminal.T2),
        ]
        self.assertEqual(forecast_headcount(jobs, self.rules).need_min, 2)

    def test_return_time_raises_headcount(self):
        jobs = [job("A", at(9)), job("B", at(9, 30))]
        no_return = PlanningRules(return_minutes=0)
        self.assertEqual(forecast_headcount(jobs, no_return).need_min, 1)
        self.assertEqual(forecast_headcount(jobs, self.rules).need_min, 2)

    def test_contactless_release_starts_early(self):
        [interval] = build_intervals(
            [job("A", at(9), leg=Leg.RELEASE, contactless=True)], self.rules
        )
        self.assertEqual((interval.start, interval.end), (at(8, 10), at(8, 50)))

    def test_contactless_intake_moves_to_free_time(self):
        jobs = [job("A", at(9)), job("B", at(9), contactless=True)]
        intervals = {
            i.job_key.reservation_id: i for i in build_intervals(jobs, self.rules)
        }
        self.assertEqual(intervals["B"].start, at(9, 25))
        self.assertEqual(forecast_headcount(jobs, self.rules).need_min, 1)

    def test_contactless_intake_moves_in_five_minute_steps(self):
        # B는 8:40부터 5분씩 옮겨 A가 끝나는 9:25에 바로 출발한다.
        jobs = [job("A", at(9)), job("B", at(9, 5), contactless=True)]
        starts = [i.start for i in build_intervals(jobs, self.rules)]
        self.assertEqual(starts, [at(8, 35), at(9, 25)])

    def test_contactless_intake_after_deadline_is_kept(self):
        [interval] = build_intervals(
            [job("A", at(19, 30), contactless=True)], self.rules
        )
        self.assertEqual(interval.start, at(19, 5))

    def test_contactless_deadline_uses_korean_time(self):
        # 같은 시각을 UTC로 전달해도 한국 시간 19:00까지 복귀한다.
        for when in (at(8), at(9)):
            with self.subTest(when=when):
                contactless = job("A", when.astimezone(UTC), contactless=True)
                last = possible_intervals(contactless, self.rules)[-1]
                self.assertEqual(last.end, at(19))

    def test_shortage_is_never_negative(self):
        self.assertEqual(count_shortage(4, 3), 1)
        self.assertEqual(count_shortage(2, 3), 0)

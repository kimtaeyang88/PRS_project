from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.driver import ConfirmedAssignment, DriverAvailability
from features.driver.domain.enums import AssignReason, Handover, Leg, Shift, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.assignment import recommend_assignments
from features.driver.domain.service.selection import select_candidates

KST = timezone(timedelta(hours=9))


def at(hour, minute=0):
    return datetime(2026, 12, 28, hour, minute, tzinfo=KST)


def intake(rid, when, terminal=Terminal.T1, handover=Handover.FACE_TO_FACE):
    return DriverJob(rid, Leg.INTAKE, terminal, when, handover)


def driver(driver_id, shift=Shift.ALL_DAY):
    return DriverAvailability(driver_id, True, shift)


def busy(driver_id, start, end):
    interval = BusyInterval(JobKey("OLD", Leg.INTAKE), start, end)
    return ConfirmedAssignment(driver_id, Terminal.T1, interval)


class AssignmentTest(TestCase):
    def setUp(self):
        self.rules = PlanningRules()

    def plan(self, jobs, drivers, confirmed=()):
        selected = select_candidates(jobs, drivers, self.rules, confirmed)
        return recommend_assignments(
            jobs, selected.candidates, drivers, self.rules, confirmed
        )

    def picks(self, plan):
        return {
            r.assignment.interval.job_key.reservation_id: (
                r.assignment.driver_id,
                r.reason,
            )
            for r in plan.recommendations
        }

    def test_overlapping_jobs_get_different_drivers(self):
        plan = self.plan(
            [intake("A", at(9)), intake("B", at(9))], [driver("D1"), driver("D2")]
        )
        self.assertEqual(
            self.picks(plan),
            {
                "A": ("D1", AssignReason.LIST_ORDER),
                "B": ("D2", AssignReason.ONLY_CANDIDATE),
            },
        )

    def test_driver_with_fewest_jobs_comes_first(self):
        confirmed = [busy("D1", at(6), at(7))]
        plan = self.plan([intake("A", at(9))], [driver("D1"), driver("D2")], confirmed)
        self.assertEqual(self.picks(plan)["A"], ("D2", AssignReason.FEWEST_JOBS))

    def test_wider_gap_breaks_tie(self):
        confirmed = [busy("D1", at(7), at(8, 20)), busy("D2", at(6), at(7))]
        plan = self.plan([intake("A", at(9))], [driver("D1"), driver("D2")], confirmed)
        self.assertEqual(self.picks(plan)["A"], ("D2", AssignReason.WIDEST_GAP))
        # 9:00 약속은 8:30에 출발한다. D1은 앞 일정 종료 8:20 뒤 10분 여유로 딱 맞고, D2는 6:00~7:00 뒤 1시간 30분이다.
        self.assertEqual(plan.recommendations[0].gap, timedelta(hours=1, minutes=30))

    def test_job_with_fewer_candidates_is_placed_first(self):
        # A가 먼저 출발하지만, B는 종일 기사만 갈 수 있어 B부터 정해야 한다.
        # A 11:35 약속은 11:05~11:55라 오전 기사도 갈 수 있다(복귀 12:00 이전).
        # B 11:45 약속은 11:15~12:05라 오전 기사는 갈 수 없다(복귀가 12:00을 넘음). A와 시간이 겹친다.
        jobs = [intake("A", at(11, 35)), intake("B", at(11, 45))]
        drivers = [driver("ALL"), driver("AM", Shift.MORNING)]
        plan = self.plan(jobs, drivers)
        picks = self.picks(plan)
        self.assertEqual((picks["A"][0], picks["B"][0]), ("AM", "ALL"))
        self.assertEqual(plan.unassigned_keys, ())

    def test_contactless_intake_waits_for_the_same_driver(self):
        jobs = [
            intake("A", at(9), handover=Handover.CONTACTLESS),
            intake("B", at(9)),
        ]
        plan = self.plan(jobs, [driver("D1")])
        # B가 9:20에 끝나고 10분 여유 뒤인 9:30에 A를 시작한다.
        self.assertEqual(plan.recommendations[1].assignment.interval.start, at(9, 30))
        self.assertEqual(
            [r.gap for r in plan.recommendations], [timedelta(minutes=10)] * 2
        )

    def test_job_without_free_driver_is_left_to_manager(self):
        plan = self.plan([intake("A", at(9)), intake("B", at(9))], [driver("D1")])
        self.assertEqual(plan.unassigned_keys, (JobKey("B", Leg.INTAKE),))
        self.assertIsNone(plan.recommendations[0].gap)

    def test_same_day_intake_and_release_are_separate_jobs(self):
        # 같은 예약이라도 입고는 오전 기사, 출고는 오후 기사만 갈 수 있다.
        jobs = [
            intake("A", at(9)),
            DriverJob("A", Leg.RELEASE, Terminal.T1, at(18)),
        ]
        drivers = [driver("AM", Shift.MORNING), driver("PM", Shift.AFTERNOON)]
        plan = self.plan(jobs, drivers)
        self.assertEqual(
            [
                (r.assignment.interval.job_key, r.assignment.driver_id)
                for r in plan.recommendations
            ],
            [(JobKey("A", Leg.INTAKE), "AM"), (JobKey("A", Leg.RELEASE), "PM")],
        )
        self.assertEqual(plan.unassigned_keys, ())

    def test_no_jobs(self):
        plan = self.plan([], [driver("D1")])
        self.assertEqual((plan.recommendations, plan.unassigned_keys), ((), ()))

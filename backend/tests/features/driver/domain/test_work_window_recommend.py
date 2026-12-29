"""근무 구간이 있는 기사의 배정 추천 (선별과 같은 근무 시간 규칙을 쓰는지 확인)

select_candidates는 근무 구간(work_windows)으로 가능 기사를 고르므로
recommend_assignments도 같은 구간 안의 출발 시각만 골라야 한다.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Handover, Leg, Shift, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.assignment import recommend_assignments
from features.driver.domain.service.selection import select_candidates

KST = timezone(timedelta(hours=9))


def at(hour, minute=0):
    return datetime(2026, 12, 28, hour, minute, tzinfo=KST)


@dataclass(frozen=True)
class Window:
    """근무 구간 (공통 테스트가 agent_2를 가져오지 않도록 모양만 같은 객체)"""

    start: datetime
    end: datetime


@dataclass(frozen=True)
class Roster(DriverAvailability):
    """근무 구간이 붙은 근무표 (공통 DriverAvailability를 확장한 테스트용 객체)"""

    work_windows: tuple[Window, ...] = ()


def contactless_intake(rid, when):
    return DriverJob(rid, Leg.INTAKE, Terminal.T1, when, Handover.CONTACTLESS)


def roster(driver_id, shift, *windows):
    return Roster(driver_id, True, shift, tuple(Window(*w) for w in windows))


class RecommendInsideWindowTest(TestCase):
    """입고 T1은 약속 25분 전에 출발하고 비대면 입고는 출발을 5분씩 미룰 수 있다.

    점유는 50분, 회수 마감은 19:00이라 마지막 출발 후보는 18:10이다.
    """

    def setUp(self):
        self.rules = PlanningRules()

    def recommend(self, job, driver):
        selected = select_candidates([job], [driver], self.rules)
        plan = recommend_assignments([job], selected.candidates, [driver], self.rules)
        return selected, plan

    def test_afternoon_window_departs_at_window_start(self):
        # 12:40 약속의 첫 출발 후보는 12:15이고 5분씩 9번 미루면 13:00이 구간의 첫 후보다.
        job = contactless_intake("A", at(12, 40))
        driver = roster("D1", Shift.AFTERNOON, (at(13), at(19)))
        selected, plan = self.recommend(job, driver)
        self.assertEqual(selected.candidates[0].driver_ids, ("D1",))
        self.assertEqual(plan.unassigned_keys, ())
        self.assertEqual(
            [r.assignment.interval.start for r in plan.recommendations], [at(13)]
        )

    def test_split_windows_skip_the_gap_between_windows(self):
        # 9:30 약속의 첫 출발 후보는 9:05라 오전 구간(5~9시)을 벗어났다.
        # 5분씩 47번 미루면 13:00이 두 번째 구간의 첫 후보다.
        job = contactless_intake("A", at(9, 30))
        driver = roster("D1", Shift.ALL_DAY, (at(5), at(9)), (at(13), at(19)))
        selected, plan = self.recommend(job, driver)
        self.assertEqual(selected.candidates[0].driver_ids, ("D1",))
        self.assertEqual(plan.unassigned_keys, ())
        self.assertEqual(
            [r.assignment.interval.start for r in plan.recommendations], [at(13)]
        )

    def test_window_decides_even_when_shift_says_morning(self):
        # shift는 오전이지만 구간은 13~19시다. 12:40 약속의 첫 후보 12:15는 오후이므로
        # shift만 보면 갈 수 없지만 구간 기준으로는 13:00에 출발한다.
        job = contactless_intake("A", at(12, 40))
        driver = roster("D1", Shift.MORNING, (at(13), at(19)))
        selected, plan = self.recommend(job, driver)
        self.assertEqual(selected.candidates[0].driver_ids, ("D1",))
        self.assertEqual(plan.unassigned_keys, ())
        self.assertEqual(
            [r.assignment.interval.start for r in plan.recommendations], [at(13)]
        )

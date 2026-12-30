"""알려진 차이: 공통 배정 코드(assignment·adjustment·replacement)가 근무 구간을 받지 않는다

select_candidates는 근무 구간(work_windows)으로 가능 기사를 고르지만 공통 배정 코드는
shift로만 출발 시각을 계산한다. 이 파일의 xfail(strict) 테스트는 병합 때 제안할 동작
(proposal/common-work-windows 브랜치)을 기록한다. 공통 코드가 근무 구간을 받게 되면
XPASS로 실패하므로 그때 xfail 표시를 지운다.
"""

import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import TestCase

import pytest

from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import ConfirmedAssignment, DriverAvailability
from features.driver.domain.enums import AssignReason, Handover, Leg, Shift, Terminal
from features.driver.domain.job import DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.adjustment import (
    DriverChoice,
    InvalidPlan,
    change_drivers,
    check_plan,
)
from features.driver.domain.service.assignment import (
    AssignmentPlan,
    RecommendedAssignment,
    recommend_assignments,
)
from features.driver.domain.service.replacement import (
    find_all_replacements,
    replace_driver,
)
from features.driver.domain.service.schedule import possible_intervals
from features.driver.domain.service.selection import select_candidates
from tests.features.driver.application.selection.test_handoff_contract import (
    load_handoff_inputs,
)

GAP_REASON = "공통 배정 코드가 근무 구간을 받지 않음 — 병합 때 제안(proposal/common-work-windows)"
# raises를 좁혀 둔 이유: 다른 예외(TypeError 등)는 알려진 차이가 아니라 고장이므로 실패로 드러나야 한다.
# 현재 공통 코드가 실제로 내는 예외 종류별로 표시를 나눈다.
GAP = pytest.mark.xfail(strict=True, raises=AssertionError, reason=GAP_REASON)
GAP_INVALID_PLAN = pytest.mark.xfail(strict=True, raises=InvalidPlan, reason=GAP_REASON)
GAP_INDEX = pytest.mark.xfail(strict=True, raises=IndexError, reason=GAP_REASON)

KST = timezone(timedelta(hours=9))


def at(hour, minute=0):
    return datetime(2026, 12, 28, hour, minute, tzinfo=KST)


@dataclass(frozen=True)
class Window:
    """근무 구간 (공통 테스트가 가능 기사 선별 코드를 가져오지 않도록 모양만 같은 객체)"""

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

    @GAP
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

    @GAP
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

    @GAP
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


A = JobKey("A", Leg.INTAKE)


class AdjustmentInsideWindowTest(TestCase):
    """기사를 바꾸거나 승인 직전에 확인할 때도 근무 구간으로 판정한다.

    D1은 shift가 오전이지만 구간은 13~19시, D2는 shift가 종일이고 구간은 13~19시다.
    12:40 비대면 입고 A의 출발 후보는 12:15부터이고 구간 안 첫 후보는 13:00이다.
    """

    def setUp(self):
        self.rules = PlanningRules()
        self.job = contactless_intake("A", at(12, 40))
        self.drivers = [
            roster("D1", Shift.MORNING, (at(13), at(19))),
            roster("D2", Shift.ALL_DAY, (at(13), at(19))),
        ]
        self.candidates = select_candidates(
            [self.job], self.drivers, self.rules
        ).candidates

    def plan_of(self, driver_id, start):
        interval = next(
            i for i in possible_intervals(self.job, self.rules) if i.start == start
        )
        assignment = ConfirmedAssignment(driver_id, self.job.terminal, interval)
        recommended = RecommendedAssignment(assignment, None, AssignReason.LIST_ORDER)
        return AssignmentPlan((recommended,), ())

    def change_to(self, driver_id):
        changed = change_drivers(
            self.plan_of("D1", at(13)),
            [DriverChoice(A, driver_id)],
            AssignReason.MANAGER_SELECTED,
            [self.job],
            self.candidates,
            self.drivers,
            self.rules,
            (),
        )
        return [r.assignment.interval.start for r in changed.recommendations]

    @GAP_INVALID_PLAN
    def test_changed_driver_with_morning_shift_departs_inside_window(self):
        # D1은 shift가 오전이라 되돌린 공통 코드는 13:00 출발을 만들지 못한다.
        self.assertEqual(self.change_to("D1"), [at(13)])

    @GAP
    def test_changed_driver_with_all_day_shift_departs_inside_window(self):
        # D2는 shift가 종일이지만 되돌린 공통 코드는 12:15 출발을 만든다(구간은 13시 시작).
        self.assertEqual(self.change_to("D2"), [at(13)])

    @GAP_INVALID_PLAN
    def test_check_plan_accepts_departure_inside_window_with_morning_shift(self):
        # shift만 보면 갈 수 없는 D1도 구간 안인 13:00 출발이면 승인할 수 있다.
        plan = self.plan_of("D1", at(13))
        check_plan(plan, [self.job], self.drivers, self.rules, ())

    def test_check_plan_accepts_departure_inside_window_with_all_day_shift(self):
        plan = self.plan_of("D2", at(13))
        check_plan(plan, [self.job], self.drivers, self.rules, ())

    @GAP
    def test_check_plan_rejects_departure_before_window(self):
        # 12:15 출발은 D2의 shift(종일)로는 통과하지만 근무 구간(13시 시작) 밖이다.
        plan = self.plan_of("D2", at(12, 15))
        with self.assertRaises(InvalidPlan):
            check_plan(plan, [self.job], self.drivers, self.rules, ())


class ReplacementInsideWindowTest(TestCase):
    """대신 갈 기사를 정할 때도 근무 구간으로 시간을 계산한다."""

    def setUp(self):
        self.rules = PlanningRules()
        self.job = contactless_intake("A", at(12, 40))
        # D1은 이미 12:15에 출발하는 배정을 가진 종일 기사다.
        first = possible_intervals(self.job, self.rules)[0]
        self.assertEqual(first.start, at(12, 15))
        self.current = Assignment(
            "ASG-A", ConfirmedAssignment("D1", self.job.terminal, first), "M1"
        )

    def replace(self, new_driver, *drivers):
        return replace_driver(
            self.current,
            new_driver,
            "NEW",
            "M2",
            [self.job],
            [self.current],
            [roster("D1", Shift.ALL_DAY, (at(5), at(19))), *drivers],
            self.rules,
        )

    @GAP_INDEX
    def test_replacement_departs_inside_window_when_shift_disagrees(self):
        # D3는 shift가 오전이지만 구간은 13~19시라 13:00에 출발한다.
        d3 = roster("D3", Shift.MORNING, (at(13), at(19)))
        new = self.replace("D3", d3)
        self.assertEqual(new.detail.interval.start, at(13))
        self.assertFalse(self.current.is_active)

    def test_find_all_replacements_uses_window(self):
        d3 = roster("D3", Shift.MORNING, (at(13), at(19)))
        d4 = roster("D4", Shift.ALL_DAY, (at(5), at(9)))
        found = find_all_replacements(
            [self.job],
            [self.current],
            [roster("D1", Shift.ALL_DAY, (at(5), at(19))), d3, d4],
            self.rules,
        )
        # D4의 구간(5~9시)에는 후보 출발 시각(12:15~18:10)이 하나도 들지 않는다.
        self.assertEqual(found, {"ASG-A": ("D3",)})

    @GAP
    def test_no_interval_raises_invalid_plan_and_keeps_assignment(self):
        # D3 행이 둘이고 첫 행의 구간(5~6시)에는 갈 수 있는 시간이 없다.
        # 가능 기사 확인은 통과하지만 시간을 계산하면 빈 목록이 되는 입력이다.
        rows = (
            roster("D3", Shift.ALL_DAY, (at(5), at(6))),
            roster("D3", Shift.ALL_DAY, (at(13), at(19))),
        )
        with self.assertRaises(InvalidPlan):
            self.replace("D3", *rows)
        self.assertTrue(self.current.is_active)


class HandoffDepartureInsideWindowTest(TestCase):
    """가능 기사 선별 입력 읽기 → 선별 → 공통 배정 추천을 이어서 돌린 배정 출발 시각 (넘김 계약의 알려진 차이)"""

    @GAP
    def test_handoff_departures_are_inside_driver_windows(self):
        # 손계산: 배정 순서는 후보 수가 적은 R4(0명) → R1(1명) → R3(3명) → 비대면 R2
        # R1 D1 08:00 / R3 D2(배정 0건이 D2뿐) 13:40
        # R2 첫 구간 안 후보는 13:00: D1 여유 4시간10분(R1 08:50 종료), D2 10분(R3 14:20 종료 뒤 14:30),
        #   D3 2시간10분(16:00 확정) → 배정 수가 모두 1건이라 여유가 가장 긴 D1
        with tempfile.TemporaryDirectory() as tmp:
            inputs = load_handoff_inputs(Path(tmp))
        rules = PlanningRules()
        selected = select_candidates(
            inputs.jobs,
            inputs.availability,
            rules,
            inputs.confirmed,
            inputs.excluded_driver_ids,
        )
        plan = recommend_assignments(
            inputs.jobs,
            selected.candidates,
            inputs.availability,
            rules,
            inputs.confirmed,
        )
        self.assertEqual(
            [
                (
                    r.assignment.interval.job_key.reservation_id,
                    r.assignment.driver_id,
                    r.assignment.interval.start.strftime("%H:%M"),
                )
                for r in plan.recommendations
            ],
            [("R1", "D1", "08:00"), ("R2", "D1", "13:00"), ("R3", "D2", "13:40")],
        )
        # 추천된 작업과 추천하지 못한 작업(R4)이 겹치지 않고 모두 한 번씩
        placed = [r.assignment.interval.job_key for r in plan.recommendations]
        self.assertEqual(plan.unassigned_keys, (JobKey("R4", Leg.INTAKE),))
        self.assertEqual(len(placed) + len(plan.unassigned_keys), len(inputs.jobs))
        windows = {d.driver_id: d.work_windows for d in inputs.availability}
        for r in plan.recommendations:
            start = r.assignment.interval.start
            with self.subTest(job=r.assignment.interval.job_key):
                self.assertTrue(
                    any(
                        w.start <= start < w.end
                        for w in windows[r.assignment.driver_id]
                    )
                )

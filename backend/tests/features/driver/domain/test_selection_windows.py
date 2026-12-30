from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Leg, Shift, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.rules import PlanningRules
from features.driver.domain.selection.availability import Agent2Availability, WorkWindow
from features.driver.domain.service.selection import select_candidates

KST = timezone(timedelta(hours=9))


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 5, hour, minute, tzinfo=KST)


def intake(rid: str, when: datetime) -> DriverJob:
    return DriverJob(rid, Leg.INTAKE, Terminal.T1, when)


def window(start_hour: int, end_hour: int) -> WorkWindow:
    return WorkWindow(at(start_hour), at(end_hour))


class WindowSelectionTest(TestCase):
    """가능 기사 선별 근무표(Agent2Availability)의 work_windows가 선별에 쓰이는지 확인"""

    def ids(self, job, drivers):
        result = select_candidates([job], drivers, PlanningRules())
        return result.candidates[0].driver_ids

    def test_근무_구간으로_가능_기사를_고른다(self):
        drivers = [
            Agent2Availability("AM", True, Shift.MORNING, (window(5, 11),)),
            Agent2Availability("PM", True, Shift.AFTERNOON, (window(13, 19),)),
            Agent2Availability("ALL", True, Shift.ALL_DAY, (window(5, 19),)),
        ]
        # 입고 T1은 약속 25분 전에 출발한다.
        cases = (
            (at(4, 55), ()),  # 4:30 출발은 어느 구간에도 안 든다
            (at(5, 25), ("AM", "ALL")),  # 5:00 출발은 구간 시작
            (at(11, 25), ("ALL",)),  # 11:00 출발은 오전 구간 끝
            (at(12, 59), ("ALL",)),  # 12:34 출발은 오전·오후 사이
            (at(13, 25), ("PM", "ALL")),  # 13:00 출발은 오후 구간 시작
            (at(19, 24), ("PM", "ALL")),  # 18:59 출발
            (at(19, 25), ()),  # 19:00 출발은 구간 끝
        )
        for when, expected in cases:
            with self.subTest(when=when):
                self.assertEqual(self.ids(intake("R1", when), drivers), expected)

    def test_구간이_있으면_shift_표기와_달라도_구간을_따른다(self):
        drivers = [Agent2Availability("D1", True, Shift.MORNING, (window(13, 19),))]
        self.assertEqual(self.ids(intake("R1", at(14, 25)), drivers), ("D1",))
        self.assertEqual(self.ids(intake("R1", at(9, 25)), drivers), ())

    def test_구간이_없는_근무표는_shift로_판정한다(self):
        # 공통 근무표와 구간이 빈 Agent2Availability는 기존 12:00 분할을 쓴다.
        drivers = [
            DriverAvailability("COMMON", True, Shift.AFTERNOON),
            Agent2Availability("EMPTY", True, Shift.AFTERNOON),
        ]
        self.assertEqual(self.ids(intake("R1", at(15)), drivers), ("COMMON", "EMPTY"))
        self.assertEqual(self.ids(intake("R1", at(9)), drivers), ())

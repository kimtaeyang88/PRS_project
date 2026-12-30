from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.driver import DriverAvailability, WorkWindow
from features.driver.domain.enums import Leg, Shift, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.selection import select_candidates

KST = timezone(timedelta(hours=9))


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 5, hour, minute, tzinfo=KST)


def intake(rid: str, when: datetime) -> DriverJob:
    return DriverJob(rid, Leg.INTAKE, Terminal.T1, when)


def window(start_hour: int, end_hour: int) -> WorkWindow:
    return WorkWindow(at(start_hour), at(end_hour))


class WindowSelectionTest(TestCase):
    """가능 기사 선별 근무표(DriverAvailability)의 work_windows가 선별에 쓰이는지 확인"""

    def ids(self, job, drivers):
        result = select_candidates([job], drivers, PlanningRules())
        return result.candidates[0].driver_ids

    def test_근무_구간으로_가능_기사를_고른다(self):
        drivers = [
            DriverAvailability("AM", True, Shift.MORNING, (window(5, 11),)),
            DriverAvailability("PM", True, Shift.AFTERNOON, (window(13, 19),)),
            DriverAvailability("ALL", True, Shift.ALL_DAY, (window(5, 19),)),
        ]
        # 입고 T1은 약속 30분 전에 출발해 약속 20분 뒤에 복귀한다. 출발~복귀가 구간 하나 안에 들어야 한다.
        cases = (
            (at(4, 55), ()),  # 4:25 출발은 어느 구간에도 안 든다
            (at(5, 30), ("AM", "ALL")),  # 5:00 출발은 구간 시작
            (at(10, 40), ("AM", "ALL")),  # 11:00 복귀는 오전 구간 끝
            (at(10, 41), ("ALL",)),  # 11:01 복귀는 오전 구간을 넘음
            (at(12, 59), ("ALL",)),  # 12:29 출발은 오전·오후 사이
            (at(13, 29), ("ALL",)),  # 12:59 출발은 오후 구간 시작 전
            (at(13, 30), ("PM", "ALL")),  # 13:00 출발은 오후 구간 시작
            (at(18, 40), ("PM", "ALL")),  # 19:00 복귀는 오후 구간 끝
            (at(18, 41), ()),  # 19:01 복귀
        )
        for when, expected in cases:
            with self.subTest(when=when):
                self.assertEqual(self.ids(intake("R1", when), drivers), expected)

    def test_구간이_있으면_shift_표기와_달라도_구간을_따른다(self):
        drivers = [DriverAvailability("D1", True, Shift.MORNING, (window(13, 19),))]
        self.assertEqual(self.ids(intake("R1", at(14, 25)), drivers), ("D1",))
        self.assertEqual(self.ids(intake("R1", at(9, 25)), drivers), ())

    def test_구간이_없는_근무표는_shift로_판정한다(self):
        # 공통 근무표와 구간이 빈 DriverAvailability는 shift의 기준 시간(오후 12~19시)을 구간 하나로 쓴다.
        drivers = [
            DriverAvailability("COMMON", True, Shift.AFTERNOON),
            DriverAvailability("EMPTY", True, Shift.AFTERNOON),
        ]
        self.assertEqual(self.ids(intake("R1", at(15)), drivers), ("COMMON", "EMPTY"))
        self.assertEqual(self.ids(intake("R1", at(9)), drivers), ())

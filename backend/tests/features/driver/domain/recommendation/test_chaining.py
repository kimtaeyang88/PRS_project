from datetime import UTC, datetime
from unittest import TestCase

from features.driver.domain.enums import Handover, Leg, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.recommendation.chaining import find_chain
from features.driver.domain.recommendation.shuttle_timetable import shuttle_arrival
from features.driver.domain.recommendation.travel_times import FieldRules
from features.driver.domain.rules import KST

T1, T2 = Terminal.T1, Terminal.T2
CONTACTLESS = Handover.CONTACTLESS


def at(hour, minute=0):
    return datetime(2026, 12, 30, hour, minute, tzinfo=KST)


def release(time, terminal=T1, handover=Handover.FACE_TO_FACE):
    return DriverJob("OUT", Leg.RELEASE, terminal, time, handover)


def intake(time, terminal=T1, handover=Handover.FACE_TO_FACE):
    return DriverJob("IN", Leg.INTAKE, terminal, time, handover)


class ChainingTest(TestCase):
    def assert_chain(self, first, second, start, picked_up_at, end):
        chain = find_chain(first, second, FieldRules())
        self.assertEqual(
            (chain.start, chain.picked_up_at, chain.end), (start, picked_up_at, end)
        )

    def assert_no_chain(self, first, second):
        self.assertIsNone(find_chain(first, second, FieldRules()))

    def test_same_terminal(self):
        self.assert_chain(
            release(at(9)), intake(at(9, 30)), at(8, 43), at(9, 30), at(9, 50)
        )

    def test_other_terminal_by_shuttle(self):
        # 09:03 셔틀은 여유 시간이 모자라 09:13 셔틀로 09:30 도착, 10분 걸어 09:40
        self.assert_chain(
            release(at(9)), intake(at(9, 40), T2), at(8, 43), at(9, 40), at(10, 5)
        )
        self.assert_no_chain(release(at(9)), intake(at(9, 39), T2))

    def test_no_chain_after_last_shuttle(self):
        parked = intake(at(23), T1, CONTACTLESS)
        self.assert_no_chain(release(at(23, 45), T2), parked)

    def test_contactless_intake_is_picked_up_without_waiting(self):
        self.assert_chain(
            release(at(9)),
            intake(at(8), handover=CONTACTLESS),
            at(8, 43),
            at(9, 10),
            at(9, 30),
        )

    def test_contactless_intake_returns_by_deadline(self):
        parked = intake(at(17), handover=CONTACTLESS)
        self.assertEqual(
            find_chain(release(at(18, 30)), parked, FieldRules()).end, at(19)
        )
        self.assert_no_chain(release(at(18, 31)), parked)

    def test_contactless_release_is_handed_over_early(self):
        # 09:00 비대면 출고는 08:30에 주차하므로 08:45 입고를 이어서 할 수 있음
        self.assert_chain(
            release(at(9), handover=CONTACTLESS),
            intake(at(8, 45)),
            at(8, 13),
            at(8, 45),
            at(9, 5),
        )

    def test_airport_stay_is_limited(self):
        self.assertIsNotNone(find_chain(release(at(9)), intake(at(10)), FieldRules()))
        self.assert_no_chain(release(at(9)), intake(at(10, 1)))

    def test_only_release_then_intake(self):
        self.assert_no_chain(intake(at(9)), release(at(9, 30)))
        self.assert_no_chain(release(at(9)), release(at(9, 30)))

    def test_shuttle_uses_korean_time_and_last_bus(self):
        utc = at(9, 10).astimezone(UTC)
        self.assertEqual(shuttle_arrival(T1, utc), at(9, 30))
        self.assertEqual(shuttle_arrival(T2, at(9)), at(9, 34))
        self.assertIsNone(shuttle_arrival(T2, at(23, 49)))

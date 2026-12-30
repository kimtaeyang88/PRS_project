from dataclasses import FrozenInstanceError, is_dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Shift
from features.driver.domain.selection.availability import (
    Agent2Availability,
    WorkWindow,
    merge_windows,
    validate_work_date,
)

KST = timezone(timedelta(hours=9))
DAY = date(2027, 1, 5)


def at(hour: int, minute: int = 0, day: int = 5, tz=KST) -> datetime:
    return datetime(2027, 1, day, hour, minute, tzinfo=tz)


def win(start_hour: int, end_hour: int) -> WorkWindow:
    return WorkWindow(at(start_hour), at(end_hour))


class WorkWindowTest(TestCase):
    def test_시작과_종료를_담는다(self):
        window = WorkWindow(at(5), at(11))
        self.assertEqual((window.start, window.end), (at(5), at(11)))

    def test_자정을_넘는_구간을_허용한다(self):
        window = WorkWindow(at(22), at(2, day=6))
        self.assertEqual(window.end - window.start, timedelta(hours=4))

    def test_다른_시간대_표기를_허용한다(self):
        window = WorkWindow(at(20, tz=UTC), at(23, tz=UTC))
        self.assertEqual(window.start.utcoffset(), timedelta(0))

    def test_시간대가_없으면_거부한다(self):
        naive = datetime(2027, 1, 5, 5)
        with self.assertRaises(ValueError):
            WorkWindow(naive, at(11))
        with self.assertRaises(ValueError):
            WorkWindow(at(5), naive.replace(hour=11))

    def test_시작이_종료와_같거나_늦으면_거부한다(self):
        with self.assertRaises(ValueError):
            WorkWindow(at(5), at(5))
        with self.assertRaises(ValueError):
            WorkWindow(at(11), at(5))


class MergeWindowsTest(TestCase):
    def test_빈_목록은_빈_튜플이다(self):
        self.assertEqual(merge_windows([]), ())

    def test_겹치는_구간을_합친다(self):
        self.assertEqual(merge_windows([win(5, 9), win(8, 11)]), (win(5, 11),))

    def test_맞닿은_구간을_합친다(self):
        self.assertEqual(merge_windows([win(5, 9), win(9, 11)]), (win(5, 11),))

    def test_떨어진_구간은_그대로_둔다(self):
        self.assertEqual(
            merge_windows([win(5, 9), win(10, 11)]), (win(5, 9), win(10, 11))
        )

    def test_순서가_뒤섞여도_시작_순으로_합친다(self):
        shuffled = [win(14, 16), win(8, 9), win(5, 8), win(15, 18), win(10, 12)]
        self.assertEqual(merge_windows(shuffled), (win(5, 9), win(10, 12), win(14, 18)))

    def test_다른_구간에_완전히_포함된_구간은_흡수된다(self):
        self.assertEqual(merge_windows([win(5, 19), win(8, 10)]), (win(5, 19),))

    def test_시간대가_달라도_같은_순간으로_비교한다(self):
        # 05:00~09:00 KST = 전날 20:00~00:00 UTC, 09:00~11:00 KST와 맞닿음
        utc = WorkWindow(at(20, day=4, tz=UTC), at(0, tz=UTC))
        merged = merge_windows([WorkWindow(at(9), at(11)), utc])
        self.assertEqual(len(merged), 1)
        self.assertEqual((merged[0].start, merged[0].end), (at(5), at(11)))

    def test_원본_구간은_바꾸지_않는다(self):
        original = [win(8, 11), win(5, 9)]
        merge_windows(original)
        self.assertEqual(original, [win(8, 11), win(5, 9)])


class ValidateWorkDateTest(TestCase):
    def test_시작일이_근무일이면_통과한다(self):
        validate_work_date([win(5, 11), win(13, 19)], DAY)

    def test_빈_목록은_통과한다(self):
        validate_work_date([], DAY)

    def test_자정을_넘는_구간은_시작일의_근무로_통과한다(self):
        validate_work_date([WorkWindow(at(22), at(2, day=6))], DAY)

    def test_시작일이_근무일과_다르면_거부한다(self):
        with self.assertRaises(ValueError):
            validate_work_date([WorkWindow(at(22, day=4), at(2))], DAY)
        with self.assertRaises(ValueError):
            validate_work_date([win(5, 11)], date(2027, 1, 6))

    def test_구간_하나라도_다르면_거부한다(self):
        late = WorkWindow(at(5, day=6), at(11, day=6))
        with self.assertRaises(ValueError):
            validate_work_date([win(5, 11), late], DAY)

    def test_시작일은_한국_날짜로_판단한다(self):
        # 2027-01-04T20:00Z = 2027-01-05 05:00 KST → 근무일 01-05
        validate_work_date([WorkWindow(at(20, day=4, tz=UTC), at(2, tz=UTC))], DAY)
        # 2027-01-05T20:00Z = 2027-01-06 05:00 KST → 근무일 01-05 아님
        with self.assertRaises(ValueError):
            validate_work_date([WorkWindow(at(20, tz=UTC), at(23, tz=UTC))], DAY)


def window(start_hour: int, end_hour: int) -> WorkWindow:
    return WorkWindow(
        datetime(2027, 1, 5, start_hour, tzinfo=KST),
        datetime(2027, 1, 5, end_hour, tzinfo=KST),
    )


class Agent2AvailabilityTest(TestCase):
    def test_공통_근무표를_확장한다(self):
        row = Agent2Availability("D1", True)
        self.assertIsInstance(row, DriverAvailability)
        self.assertEqual(row.shift, Shift.ALL_DAY)

    def test_근무_구간_기본값은_빈_튜플이다(self):
        row = Agent2Availability("D1", True)
        self.assertEqual(row.work_windows, ())

    def test_근무_구간을_담는다(self):
        row = Agent2Availability("D1", True, Shift.MORNING, (window(5, 11),))
        self.assertEqual(row.work_windows, (window(5, 11),))

    def test_값을_바꿀_수_없다(self):
        row = Agent2Availability("D1", True)
        self.assertTrue(is_dataclass(row))
        with self.assertRaises(FrozenInstanceError):
            row.work_windows = (window(5, 11),)  # type: ignore[misc]

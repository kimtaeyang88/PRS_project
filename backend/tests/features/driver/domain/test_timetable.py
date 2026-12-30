"""셔틀 시간표가 한 곳(domain/timetable.py)에서만 나오는지 확인한다.

인원 예측(headcount.timetable.timetable)과 가능 기사 선별(shuttle_arrival)은 같은 출발 시각 목록,
같은 승차 시간을 써야 한다. 한쪽 데이터만 바뀌면 아래 비교가 깨진다.
기대값은 현장 시간표에서 손으로 읽은 값이다(T1 첫차 05:08, T2 막차 23:48 등).
"""

from datetime import datetime, timedelta
from unittest import TestCase

from features.driver.domain import timetable as shuttle
from features.driver.domain.enums import Terminal
from features.driver.domain.headcount.timetable import timetable
from features.driver.domain.recommendation.shuttle_timetable import shuttle_arrival
from features.driver.domain.rules import KST

T1, T2 = Terminal.T1, Terminal.T2


def at(minutes: int) -> datetime:
    """2026-12-30 KST 자정 이후 분 → 시각."""
    return datetime(2026, 12, 30, tzinfo=KST) + timedelta(minutes=minutes)


def headcount_departures() -> dict[Terminal, tuple[int, ...]]:
    """headcount 쪽 Timetable에서 터미널별 전체 출발 시각을 모은다. T2는 (급) 종착편을 포함한다."""
    t = timetable()
    return {T1: t.t1_t2, T2: tuple(sorted((*t.t2_t1, *t.marked_t2_t1)))}


class SingleTimetableTest(TestCase):
    def test_두_API가_같은_출발_시각_목록을_쓴다(self):
        # headcount의 각 출발 시각 d: d분에 준비되면 그 차를 타고, d+1분이면 다음 차를 탄다.
        # 목록이 한 칸이라도 다르면 이 순회에서 도착 시각이 어긋난다.
        ride = {T1: 17, T2: 20}
        for terminal, departures in headcount_departures().items():
            for index, d in enumerate(departures):
                with self.subTest(terminal=terminal, departure=d):
                    self.assertEqual(
                        shuttle_arrival(terminal, at(d)), at(d + ride[terminal])
                    )
                    following = departures[index + 1 :]
                    expected = at(following[0] + ride[terminal]) if following else None
                    self.assertEqual(shuttle_arrival(terminal, at(d + 1)), expected)

    def test_첫차_이전에_준비되면_첫차를_탄다(self):
        # T1 첫차 05:08 = 308분, T2 첫차 04:48 = 288분.
        self.assertEqual(shuttle_arrival(T1, at(0)), at(308 + 17))
        self.assertEqual(shuttle_arrival(T2, at(0)), at(288 + 20))

    def test_두_API가_같은_승차_시간을_쓴다(self):
        self.assertEqual(timetable().offsets, (17, 20))
        self.assertEqual(shuttle_arrival(T1, at(308)) - at(308), timedelta(minutes=17))
        self.assertEqual(shuttle_arrival(T2, at(288)) - at(288), timedelta(minutes=20))
        self.assertEqual(dict(shuttle.RIDE_MINUTES), {T1: 17, T2: 20})

    def test_인원_예측_표는_모듈_데이터에서_만들어진다(self):
        t = timetable()
        self.assertEqual(t.t1_t2, shuttle.DEPARTURES[T1])
        self.assertEqual(t.marked_t2_t1, shuttle.T2_MARKED)
        # (급) 종착편은 T2 23:28·23:48 두 편 → 1408·1428분.
        self.assertEqual(shuttle.T2_MARKED, (1408, 1428))
        self.assertEqual(
            tuple(sorted((*t.t2_t1, *t.marked_t2_t1))), shuttle.DEPARTURES[T2]
        )
        self.assertEqual(t.version, shuttle.VERSION)

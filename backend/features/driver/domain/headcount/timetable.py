"""인원 예측용 셔틀 출발표. 데이터는 `domain/timetable.py` 한 곳에서 읽는다(분 단위).

T1 3층 8번 → T2, T2 3층 7번 → T1. 하차 후 도보는 별도다.
차고지 셔틀은 대기 포함 총시간이므로 이 배열을 적용하지 않는다.
"""

from functools import lru_cache

from .. import timetable as shuttle
from ..enums import Terminal
from .models import Timetable


@lru_cache(maxsize=1)
def timetable() -> Timetable:
    """2026년 6월 8일 시행표 기준. 대기는 실제 출발표에서, 승차 시간은 현장 답변에서 가져온다."""
    return Timetable(
        t1_t2=shuttle.DEPARTURES[Terminal.T1],
        t2_t1=shuttle.T2_REGULAR,
        version=shuttle.VERSION,
        offsets=(shuttle.RIDE_MINUTES[Terminal.T1], shuttle.RIDE_MINUTES[Terminal.T2]),
        marked_t2_t1=shuttle.T2_MARKED,
    )

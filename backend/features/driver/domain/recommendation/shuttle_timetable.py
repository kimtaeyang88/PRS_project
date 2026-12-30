"""
<공항 셔틀 도착 시각>
터미널 사이를 오가는 인천공항 순환버스를 타고 도착하는 시각 (시간표 데이터는 domain/timetable.py 한 곳)

1. shuttle_arrival
    - 다음 셔틀을 타고 다른 터미널에 도착하는 시각
"""

from datetime import datetime, time, timedelta

from .. import timetable as shuttle
from ..enums import Terminal
from ..rules import KST

_DEPARTURES = {
    terminal: tuple(time(m // 60, m % 60) for m in minutes)
    for terminal, minutes in shuttle.DEPARTURES.items()
}
_RIDE = {
    terminal: timedelta(minutes=minutes)
    for terminal, minutes in shuttle.RIDE_MINUTES.items()
}


def shuttle_arrival(start: Terminal, ready_at: datetime) -> datetime | None:
    """
    ready_at 이후 첫 셔틀로 다른 터미널에 도착하는 시각 (그날 막차가 끝났으면 None)
    """
    local = ready_at.astimezone(KST)
    for departure in _DEPARTURES[start]:
        leaves_at = datetime.combine(local.date(), departure, tzinfo=KST)
        if leaves_at >= local:
            return leaves_at + _RIDE[start]
    return None

"""
<에이전트 1 : 필요 인원 예측 규칙>

다음 날 예약으로 필요한 기사 수를 최소 ~ 최대로 계산

1. SlotCount
    - 특정 시각에 동시에 일하는 기사 수
2. HeadcountForecast
    - 필요 인원 예측 결과
3. forecast_headcount
    - 필요 인원 계산
4. count_shortage
    - 확정 인원 대비 부족한 기사 수 계산
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from ..job import DriverJob
from ..rules import PlanningRules
from .schedule import build_intervals, peak_count


@dataclass(frozen=True)
class SlotCount :
    """
    특정 시각에 동시에 일하는 기사 수
    """

    time : datetime  # 기준 시각
    count : int      # 동시에 필요한 기사 수


@dataclass(frozen=True)
class HeadcountForecast :
    """
    필요 인원 예측 결과
    """

    need_min : int                   # 최소 필요 인원
    need_max : int                   # 최대 필요 인원 (여유 시간 포함)
    peak_at : datetime | None        # 가장 바쁜 시각 (예약이 없으면 None)
    by_slot : tuple[SlotCount, ...]  # 시각별 필요 인원


# 필요 인원 예측 계산
def forecast_headcount(
        jobs : Sequence[DriverJob],
        rules : PlanningRules) -> HeadcountForecast :
    """
    필요 인원 계산

    - 최소 : 동시에 겹치는 일정 수의 최댓값
    - 최대 : 만차 / 연속 일정 여유를 더했을 때의 최댓값
    """
    intervals = build_intervals(jobs, rules)
    buffered = [replace(i, end=i.end + rules.extra_buffer) for i in intervals]

    # 겹치는 수가 바뀔 수 있는 시각만 계산
    times = sorted({t for i in intervals for t in (i.start, i.end)})
    by_slot = tuple(
        SlotCount(t, sum(i.start <= t < i.end for i in intervals)) for t in times
    )
    peak = max(by_slot, key=lambda s : s.count, default=None)

    return HeadcountForecast(
        need_min=peak_count(intervals),
        need_max=peak_count(buffered),
        peak_at=peak.time if peak else None,
        by_slot=by_slot,
    )


# 확정 인원 대비 부족한 기사 수
def count_shortage(
        confirmed_headcount : int,
        available_count : int) -> int :
    """
    관리자가 확정한 인원보다 출근 가능한 기사가 몇 명 부족한지 계산
    """
    return max(confirmed_headcount - available_count, 0)

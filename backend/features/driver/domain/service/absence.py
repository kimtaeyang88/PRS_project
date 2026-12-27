"""
<당일 결원 처리 규칙>
- 기사가 당일에 갑자기 못 나오게 됐을 때 쓰는 규칙

1. mark_absent
    - 근무표에서 결원 기사를 출근 불가로 변경
2. release_absent_driver
    - 결원 기사의 남은 배정 해제
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

from ..assignment import Assignment
from ..driver import DriverAvailability


# 근무표에서 결원 기사를 출근 불가로 변경
def mark_absent(
        driver_id : str,
        availability : Sequence[DriverAvailability]) -> list[DriverAvailability] :
    """
    결원 기사만 출근 불가로 바꾼 근무표 반환 (다시 추천되지 않도록 함)
    """
    return [
        replace(a, available=False) if a.driver_id == driver_id else a
        for a in availability
    ]


# 결원 기사의 남은 배정 해제
def release_absent_driver(
        driver_id : str,
        absent_from : datetime,
        assignments : Sequence[Assignment]) -> list[Assignment] :
    """
    결원 시각 이후에 출발하는 배정만 해제하고 해제한 배정을 반환

    - 이미 출발한 배정과 다른 기사의 배정은 그대로 유지
    """
    released = [
        a
        for a in assignments
        if a.is_active
        and a.detail.driver_id == driver_id
        and a.detail.interval.start >= absent_from
    ]
    for assignment in released :
        assignment.release()
    return released

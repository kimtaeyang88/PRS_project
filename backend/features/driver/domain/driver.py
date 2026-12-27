"""
<기사 출근 및 확정 배정 모델 정의>

가능 기사 선별에 쓰는 기사 상태 정보

1. DriverAvailability
    - 관리자가 확인한 기사 한 명의 하루 출근 정보
2. ConfirmedAssignment
    - 이미 확정되어 바꾸지 않는 배정
"""

from dataclasses import dataclass

from .enums import Shift, Terminal
from .job import BusyInterval


@dataclass(frozen=True)
class DriverAvailability :
    """
    관리자가 확인한 기사 한 명의 하루 출근 정보
    """

    driver_id : str                   # 기사 식별자
    available : bool                  # 당일 출근 가능 여부
    shift : Shift = Shift.ALL_DAY     # 근무 시간대 (기본 : 종일)


@dataclass(frozen=True)
class ConfirmedAssignment :
    """
    이미 확정되어 바꾸지 않는 배정
    """

    driver_id : str          # 기사 식별자
    terminal : Terminal      # 배정된 공항 터미널 (T1 / T2)
    interval : BusyInterval  # 확정 점유 시간 구간

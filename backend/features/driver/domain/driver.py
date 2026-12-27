"""
<기사, 출근 및 확정 배정 모델 정의>

기사 정보와 가능 기사 선별에 쓰는 기사 상태 정보

1. Driver (Entity)
    - 기사 한 명
2. DriverAvailability
    - 관리자가 확인한 기사 한 명의 하루 출근 정보
3. ConfirmedAssignment
    - 이미 확정되어 바꾸지 않는 배정
"""

from dataclasses import dataclass

from .enums import Shift, Terminal
from .job import BusyInterval


@dataclass(eq=False)
class Driver :
    """
    기사 한 명 (이름이 바뀌어도 번호가 같으면 같은 기사)
    """

    driver_id : str   # 기사 식별자
    name : str        # 기사 이름
    phone : str = ""  # 전화번호 (없으면 빈 값)


    def __eq__(self, other : object) -> bool :
        return isinstance(other, Driver) and self.driver_id == other.driver_id


    def __hash__(self) -> int :
        return hash(self.driver_id)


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

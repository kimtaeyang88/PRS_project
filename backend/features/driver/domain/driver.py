"""
<기사, 출근 및 확정 배정 모델 정의>

기사 정보와 가능 기사 선별에 쓰는 기사 상태 정보

1. Driver (Entity)
    - 기사 한 명
2. WorkWindow
    - 근무 구간 하나 (시간대가 붙은 시작 / 종료 시각, 자정을 넘을 수 있음)
3. DriverAvailability
    - 관리자가 확인한 기사 한 명의 하루 출근 정보 (근무 구간, 출근지 포함)
4. ConfirmedAssignment
    - 이미 확정되어 바꾸지 않는 배정
"""

from dataclasses import dataclass
from datetime import datetime

from .enums import Shift, Terminal
from .job import BusyInterval

GARAGE = "G"  # 출근지 표기: 차고지 (인원 예측의 경로 계산이 쓰는 표기와 같음)


@dataclass(eq=False)
class Driver:
    """
    기사 한 명 (이름이 바뀌어도 번호가 같으면 같은 기사)
    """

    driver_id: str  # 기사 식별자
    name: str  # 기사 이름
    phone: str = ""  # 전화번호 (없으면 빈 값)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Driver) and self.driver_id == other.driver_id

    def __hash__(self) -> int:
        return hash(self.driver_id)


@dataclass(frozen=True)
class WorkWindow:
    """
    근무 구간 하나 (시작 이상 종료 미만, 시간대 필수)
    """

    start: datetime  # 근무 시작 시각 (시간대 포함)
    end: datetime  # 근무 종료 시각 (시간대 포함, 시작보다 뒤)

    def __post_init__(self) -> None:
        for value in (self.start, self.end):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"시간대가 없는 근무 시각입니다: {value}")
        if self.start >= self.end:
            raise ValueError(
                f"근무 시작이 종료보다 빨라야 합니다: {self.start} ~ {self.end}"
            )


@dataclass(frozen=True)
class DriverAvailability:
    """
    관리자가 확인한 기사 한 명의 하루 출근 정보
    """

    driver_id: str  # 기사 식별자
    available: bool  # 당일 출근 가능 여부
    shift: Shift = Shift.ALL_DAY  # 근무 시간대 (기본 : 종일)
    # 근무 구간 (비어 있으면 근무 시간대(shift)의 기준 시간을 구간 하나로 봄: PlanningRules.effective_windows)
    work_windows: tuple[WorkWindow, ...] = ()
    start_location: str = GARAGE  # 출근지 (기본 : 차고지)


@dataclass(frozen=True)
class ConfirmedAssignment:
    """
    이미 확정되어 바꾸지 않는 배정
    """

    driver_id: str  # 기사 식별자
    terminal: Terminal  # 배정된 공항 터미널 (T1 / T2)
    interval: BusyInterval  # 확정 점유 시간 구간

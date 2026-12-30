"""
<agent 2 임시 근무표 모델>

공통 DriverAvailability에는 근무 시간이 없으므로 agent 2 안에서만 상속으로 확장
병합 후 공통 entity 협의 결과에 맞춰 entities.py의 연결만 바꾼다

1. WorkWindow
    - 근무 구간 하나 (시간대가 붙은 시작 / 종료 시각, 자정을 넘을 수 있음)
2. Agent2Availability
    - 기사 한 명의 하루 근무표 (근무 구간 목록 포함)
      근무 구간이 없을 때: 가능 기사 선별 서비스(load_selection_inputs)는 출근 가능이어도 결근으로 바꾸고,
      공통 select_candidates에 직접 넘기면 shift로 판정 (구간이 있으면 구간만 보고 shift는 보지 않음)
3. merge_windows
    - 겹치거나 맞닿은 근무 구간을 합쳐 시작 순으로 정렬
4. validate_work_date
    - 근무 구간이 근무표 날짜의 근무인지 확인 (자정을 넘는 구간은 시작일의 근무)
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from features.driver.domain.driver import DriverAvailability
from features.driver.domain.rules import KST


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
class Agent2Availability(DriverAvailability):
    """
    기사 한 명의 하루 근무표 (공통 출근 정보 + 근무 구간)
    """

    work_windows: tuple[
        WorkWindow, ...
    ] = ()  # 근무 구간 (없으면 서비스는 결근으로 봄, 공통 선별에 직접 넘기면 shift로 판정)


def merge_windows(windows: Iterable[WorkWindow]) -> tuple[WorkWindow, ...]:
    """
    근무 구간을 시작 순으로 정렬하고 겹치거나 맞닿은(끝 == 다음 시작) 구간을 하나로 합침
    """
    merged: list[WorkWindow] = []
    for window in sorted(windows, key=lambda w: (w.start, w.end)):
        if merged and window.start <= merged[-1].end:
            last = merged[-1]
            merged[-1] = WorkWindow(last.start, max(last.end, window.end))
        else:
            merged.append(window)
    return tuple(merged)


def validate_work_date(windows: Iterable[WorkWindow], work_date: date) -> None:
    """
    구간 시작의 한국 날짜가 근무표 날짜와 다르면 ValueError (자정을 넘는 구간은 시작일의 근무)
    """
    for window in windows:
        start_date = window.start.astimezone(KST).date()
        if start_date != work_date:
            raise ValueError(
                f"근무 구간 시작일({start_date})이 근무일({work_date})과 다릅니다: "
                f"{window.start} ~ {window.end}"
            )

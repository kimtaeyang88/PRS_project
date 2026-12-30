"""
<근무 구간 정리 규칙>

근무 구간(WorkWindow, domain/driver.py)을 합치고 근무일을 확인하는 함수
가능 기사 선별의 저장소 읽기에서 씀

1. merge_windows
    - 겹치거나 맞닿은 근무 구간을 합쳐 시작 순으로 정렬
2. validate_work_date
    - 근무 구간이 근무표 날짜의 근무인지 확인 (자정을 넘는 구간은 시작일의 근무)
"""

from collections.abc import Iterable
from datetime import date

from features.driver.domain.driver import WorkWindow
from features.driver.domain.rules import KST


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

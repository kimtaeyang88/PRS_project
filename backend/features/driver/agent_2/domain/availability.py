"""
<agent 2 임시 근무표 모델>

공통 DriverAvailability에는 근무 시작·종료 시각이 없으므로 agent 2 안에서만 상속으로 확장
병합 후 공통 entity 협의 결과에 맞춰 entities.py의 연결만 바꾼다

1. Agent2Availability
    - 기사 한 명의 하루 근무표 (근무 시작 / 종료 시각 포함)
"""

from dataclasses import dataclass
from datetime import time

from features.driver.domain.driver import DriverAvailability


@dataclass(frozen=True)
class Agent2Availability(DriverAvailability):
    """
    기사 한 명의 하루 근무표 (공통 출근 정보 + 근무 시간)
    """

    work_start: time | None = None  # 근무 시작 시각 (한국 시간, 없으면 미정)
    work_end: time | None = None  # 근무 종료 시각 (한국 시간, 없으면 미정)

"""
<예약 작업 및 점유 구간 모델 정의>

배정 계산에 쓰는 예약 정보
예약 테이블 자체는 예약 도메인이 소유

1. JobKey
    - 작업 1건을 구분하는 값 (예약 식별자 + 입고 / 출고)
2. DriverJob
    - 기사 1명이 필요한 입고 또는 출고 1건
3. BusyInterval
    - 기사가 한 건에 묶이는 점유 시간 구간
"""

from dataclasses import dataclass
from datetime import datetime

from .enums import Handover, Leg, Terminal


@dataclass(frozen=True, order=True)
class JobKey :
    """
    작업 1건을 구분하는 값

    - 예약 1건에 입고와 출고가 모두 있으므로 예약 식별자만으로는 구분할 수 없음
    """

    reservation_id : str  # 예약 식별자
    leg : Leg             # 입고 / 출고 구분


@dataclass(frozen=True)
class DriverJob :
    """
    기사 1명이 필요한 입고 또는 출고 1건
    """

    reservation_id : str                         # 예약 식별자
    leg : Leg                                    # 입고 / 출고 구분
    terminal : Terminal                          # 공항 터미널 (T1 / T2)
    scheduled_at : datetime                      # 고객 약속 시각
    handover : Handover = Handover.FACE_TO_FACE  # 인계 방식 (기본 : 대면)


    @property
    def key(self) -> JobKey :
        """
        이 작업을 구분하는 값
        """
        return JobKey(self.reservation_id, self.leg)


    @property
    def is_flexible(self) -> bool :
        """
        비대면 입고는 고객이 차를 맡긴 뒤 당일 안에만 회수하면 된다
        """
        return self.leg is Leg.INTAKE and self.handover is Handover.CONTACTLESS


@dataclass(frozen=True)
class BusyInterval :
    """
    기사가 한 건에 묶이는 구간 (끝 시각 미포함)
    """

    job_key : JobKey  # 어떤 작업인지 (예약 + 입고 / 출고)
    start : datetime  # 출발 시각
    end : datetime    # 복귀 시각 (미포함)

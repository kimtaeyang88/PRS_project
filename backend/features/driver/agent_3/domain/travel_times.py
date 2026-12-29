"""
<현장 이동 시간 정의>

현장에서 답한 이동 시간을 배정 계산에 쓰는 형태로 정리
공통 파일(enums.py, rules.py)에 합치기 전까지 따로 보관

1. Transport / Traffic
    - 기사의 이동 수단 / 도로 상황
2. FieldRules
    - 현장 이동 시간을 적용한 배정 기준값
"""

from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from ...domain.enums import Leg, Terminal
from ...domain.rules import PlanningRules


# 기사가 무엇을 타고 이동하는가
class Transport(StrEnum):
    SHUTTLE = "SHUTTLE"  # 공항 셔틀
    COMPANY_CAR = "COMPANY_CAR"  # 회사 차량


# 길이 막히는가
class Traffic(StrEnum):
    NORMAL = "NORMAL"  # 평소
    CONGESTED = "CONGESTED"  # 막힐 때


# 기사 혼자 차고지와 터미널 사이를 이동하는 시간(분)
_WITHOUT_CUSTOMER_CAR = {
    # 공항 셔틀 이용 시 (셔틀은 대기 시간 포함)
    (Transport.SHUTTLE, Terminal.T1): {Traffic.NORMAL: 30, Traffic.CONGESTED: 40},
    (Transport.SHUTTLE, Terminal.T2): {Traffic.NORMAL: 35, Traffic.CONGESTED: 45},
    # 회사 차량 이동 시
    (Transport.COMPANY_CAR, Terminal.T1): {Traffic.NORMAL: 12, Traffic.CONGESTED: 15},
    (Transport.COMPANY_CAR, Terminal.T2): {Traffic.NORMAL: 15, Traffic.CONGESTED: 20},
}


# 1) 입고
# 고객 차로 차고지에 돌아오는 시간 (분, 촬영과 고객 설명 포함)
_INTAKE_RETURN = {
    Terminal.T1: {Traffic.NORMAL: 20, Traffic.CONGESTED: 25},
    Terminal.T2: {Traffic.NORMAL: 25, Traffic.CONGESTED: 30},
}

# 2) 출고
# 고객 차로 터미널에 가는 시간 (분)
_RELEASE_GO = {
    Terminal.T1: {Traffic.NORMAL: 12, Traffic.CONGESTED: 15},
    Terminal.T2: {Traffic.NORMAL: 15, Traffic.CONGESTED: 20},
}

# 출발 전에 차를 꺼내고 준비하는 시간 (분, 최대)
_RELEASE_PREPARE = 5


@dataclass(frozen=True)
class FieldRules(PlanningRules):
    """
    현장 이동 시간을 적용한 배정 기준값

    - 입고 : 셔틀이나 회사 차로 가서 고객 차로 복귀
    - 출고 : 고객 차로 가서 셔틀이나 회사 차로 복귀
    """

    transport: Transport = Transport.SHUTTLE  # 기사의 이동 수단
    traffic: Traffic = Traffic.NORMAL  # 도로 상황

    def travel(self, leg: Leg, terminal: Terminal) -> timedelta:
        """
        출발부터 약속 장소 도착까지 걸리는 시간 (출고는 준비 시간 포함)
        """
        if leg is Leg.INTAKE:
            return self._without_customer_car(terminal)
        go = _RELEASE_GO[terminal][self.traffic]
        return timedelta(minutes=_RELEASE_PREPARE + go)

    def duration(self, leg: Leg, terminal: Terminal) -> timedelta:
        """
        출발부터 복귀까지 걸리는 시간
        """
        if leg is Leg.INTAKE:
            back = timedelta(minutes=_INTAKE_RETURN[terminal][self.traffic])
        else:
            back = self._without_customer_car(terminal)
        return self.travel(leg, terminal) + back

    def _without_customer_car(self, terminal: Terminal) -> timedelta:
        return timedelta(
            minutes=_WITHOUT_CUSTOMER_CAR[self.transport, terminal][self.traffic]
        )

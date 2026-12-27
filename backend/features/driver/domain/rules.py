"""
<기사 배정 기준값 정의>

이동 시간, 여유 시간, 근무 기준 시각을 모아둔 곳
현장 값이 확정되면 여기만 수정

1. PlanningRules
    - 배정 계산에 쓰는 기준값과 기본 시간 계산
"""

from dataclasses import dataclass, field
from datetime import time, timedelta, timezone

from .enums import Leg, Terminal

KST = timezone(timedelta(hours=9))  # 근무 시간을 판단하는 기준 시간대 (한국)


def _default_travel_minutes() -> dict[tuple[Leg, Terminal], int] :
    """
    사무실에서 약속 장소까지 가는 시간 (분, 현장 답변)
    """
    return {
        (Leg.INTAKE, Terminal.T1) : 25,   # 입고 T1
        (Leg.INTAKE, Terminal.T2) : 35,   # 입고 T2
        (Leg.RELEASE, Terminal.T1): 20,   # 출고 T1
        (Leg.RELEASE, Terminal.T2): 30,   # 출고 T2
    }


@dataclass(frozen=True)
class PlanningRules :
    """
    배정 계산 기준값 
    ("가정"은 현장 확인 필요)
    """

    travel_minutes : dict[tuple[Leg, Terminal], int] = field(
        default_factory=_default_travel_minutes
    )                                                 # 현장 답변 : 가는 시간

    return_minutes : int | None = None                # 가정 : 복귀 시간 (None이면 가는 시간과 같음)
    terminal_move_minutes : int = 10                  # 현장 답변 : 터미널이 바뀔 때 추가 시간
    full_lot_buffer_minutes : int = 10                # 가정 : 만차 여유
    min_gap_minutes : int = 10                        # 가정 : 연속 일정 여유
    contactless_release_lead_minutes : int = 30       # 가정 : 비대면 출고 시 미리 주차하는 시간
    contactless_intake_deadline : time = time(22, 0)  # 가정 : 비대면 입고 회수 마감
    afternoon_starts_at : time = time(12, 0)          # 가정 : 오전 / 오후 근무 기준
    max_ai_attempts : int = 2                         # 설계서 : AI 조정 최대 시도 횟수



    def travel(
            self, 
            leg : Leg, 
            terminal : Terminal) -> timedelta :
        """
        출발부터 약속 장소 도착까지 걸리는 시간
        """
        return timedelta(minutes=self.travel_minutes[(leg, terminal)])


    def duration(
            self,
            leg : Leg, 
            terminal : Terminal) -> timedelta :
        """
        출발부터 복귀까지 걸리는 시간
        """
        travel = self.travel(leg, terminal)

        if self.return_minutes is None :
            return travel * 2
        
        return travel + timedelta(minutes=self.return_minutes)


    def gap(
            self, 
            before : Terminal, 
            after : Terminal) -> timedelta :
        """
        앞 건이 끝나고 다음 건을 시작하기까지 필요한 간격
        """
        move = 0 if before is after else self.terminal_move_minutes
        return timedelta(minutes=self.min_gap_minutes + move)


    @property
    def extra_buffer(self) -> timedelta :
        """
        최대 인원 계산에 더하는 여유 시간 (만차 + 연속 일정)
        """
        return timedelta(minutes=self.full_lot_buffer_minutes + self.min_gap_minutes)

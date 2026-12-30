"""
<기사 배정 기준값 정의>

이동 시간, 여유 시간, 근무 기준 시각을 모아둔 곳
가능 기사 선별, 배치 추천, 기사 배정 흐름이 모두 이 기준값 하나를 씀
현장 값이 확정되면 여기만 수정

1. PlanningRules
    - 배정 계산에 쓰는 기준값 (현장에서 답한 이동 시간, 기준 근무 시간 포함)과 시간 계산
      기준 근무 시간 (한국 시간): 오전 05~12시, 오후 12~19시, 종일 05~19시
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from .driver import DriverAvailability, WorkWindow
from .enums import Leg, Shift, Terminal, Traffic, Transport
from .job import DriverJob

KST = timezone(timedelta(hours=9))  # 근무 시간을 판단하는 기준 시간대 (한국)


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
class PlanningRules:
    """
    배정 계산 기준값 (현장 이동 시간 포함)
    ("가정"은 현장 확인 필요)

    - 입고 : 셔틀이나 회사 차로 가서 고객 차로 복귀
    - 출고 : 고객 차로 가서 셔틀이나 회사 차로 복귀
    """

    transport: Transport = Transport.SHUTTLE  # 현장 답변 : 기사의 이동 수단
    traffic: Traffic = Traffic.NORMAL  # 현장 답변 : 도로 상황
    terminal_move_minutes: int = 10  # 현장 답변 : 터미널이 바뀔 때 추가 시간
    full_lot_buffer_minutes: int = 10  # 가정 : 만차 여유
    min_gap_minutes: int = 10  # 가정 : 연속 일정 여유
    contactless_release_lead_minutes: int = (
        30  # 가정 : 비대면 출고 시 미리 주차하는 시간
    )
    # 가정 : 비대면 입고 회수 마감 (오후 기사 퇴근 시각에 맞춤)
    contactless_intake_deadline: time = time(19, 0)
    # 현장 답변 : 근무 시간 오전 05~12시, 오후 12~19시, 종일 05~19시 (12시가 오전과 오후의 경계)
    work_starts_at: time = time(5, 0)
    afternoon_starts_at: time = time(12, 0)
    work_ends_at: time = time(19, 0)
    max_ai_attempts: int = 2  # 설계서 : AI 조정 최대 시도 횟수

    def shift_hours(self, shift: Shift) -> tuple[time, time]:
        """
        근무 시간대의 기준 시작 / 종료 시각 (한국 시간)
        """
        if shift is Shift.MORNING:
            return self.work_starts_at, self.afternoon_starts_at
        if shift is Shift.AFTERNOON:
            return self.afternoon_starts_at, self.work_ends_at
        return self.work_starts_at, self.work_ends_at

    def effective_windows(
        self, availability: DriverAvailability, work_date: date
    ) -> tuple[WorkWindow, ...]:
        """
        기사의 근무 구간 (구간이 있으면 그대로, 없으면 근무 시간대의 기준 시간으로 구간 하나)
        """
        if availability.work_windows:
            return availability.work_windows
        start, end = self.shift_hours(availability.shift)
        return (
            WorkWindow(
                datetime.combine(work_date, start, KST),
                datetime.combine(work_date, end, KST),
            ),
        )

    def job_windows(
        self, availability: DriverAvailability, job: DriverJob
    ) -> tuple[WorkWindow, ...]:
        """
        작업의 근무일(약속 시각의 한국 날짜)에 기사가 일할 수 있는 근무 구간
        """
        return self.effective_windows(
            availability, job.scheduled_at.astimezone(KST).date()
        )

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

    def gap(self, before: Terminal, after: Terminal) -> timedelta:
        """
        앞 건이 끝나고 다음 건을 시작하기까지 필요한 간격
        """
        move = 0 if before is after else self.terminal_move_minutes
        return timedelta(minutes=self.min_gap_minutes + move)

    @property
    def extra_buffer(self) -> timedelta:
        """
        최대 인원 계산에 더하는 여유 시간 (만차 + 연속 일정)
        """
        return timedelta(minutes=self.full_lot_buffer_minutes + self.min_gap_minutes)

    def _without_customer_car(self, terminal: Terminal) -> timedelta:
        return timedelta(
            minutes=_WITHOUT_CUSTOMER_CAR[self.transport, terminal][self.traffic]
        )

"""전날 경로 계산에 쓰는 인원 예측 전용 값. 모든 시각은 업무일 한국 시각 00시부터 센 분이다."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from typing import NamedTuple

from features.driver.domain.enums import Handover, Leg, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.rules import KST

COMPANY_SEATS = 4  # 운전하는 차주는 기사 인원과 승객 정원에서 제외


@dataclass(frozen=True, slots=True)
class RouteJob:
    """기사 한 명이 맡는 입고 또는 출고 한 건. 공통 DriverJob에서 시각만 분 단위로 바꾼다."""

    reservation_id: str
    leg: Leg
    terminal: Terminal
    minute: int
    handover: Handover = Handover.FACE_TO_FACE

    @property
    def key(self) -> str:
        return f"{self.reservation_id}/{self.leg}"

    @property
    def out(self) -> bool:
        return self.leg == Leg.RELEASE

    @property
    def flex(self) -> bool:
        return self.leg == Leg.INTAKE and self.handover == Handover.CONTACTLESS

    @property
    def origin(self) -> str:
        return "G" if self.out else self.terminal

    @property
    def destination(self) -> str:
        return self.terminal if self.out else "G"


def as_route_jobs(jobs: Sequence[DriverJob], work_date: date) -> tuple[RouteJob, ...]:
    """시간대가 있는 시각을 한국 시각으로 바꾼 뒤 업무일과 분 단위를 확인한다."""
    out = []
    for job in jobs:
        when = job.scheduled_at
        if (
            not isinstance(when, datetime)
            or when.tzinfo is None
            or when.utcoffset() is None
        ):
            raise ValueError("시각에 시간대 정보가 필요합니다")
        local = when.astimezone(KST)
        if local.date() != work_date or local.second or local.microsecond:
            raise ValueError("KST 업무일과 분 단위 시각을 확인하세요")
        if not job.reservation_id or "/" in job.reservation_id:
            raise ValueError("예약 ID 확인")
        out.append(
            RouteJob(
                job.reservation_id,
                Leg(job.leg),
                Terminal(job.terminal),
                local.hour * 60 + local.minute,
                Handover(job.handover),
            )
        )
    return tuple(out)


@dataclass(frozen=True, slots=True)
class TravelRules:
    """팀 근무조 경계와 평소 이동 기준. 개인별 소요 시간과 간격은 기사의 값으로 조정한다.

    근무조 경계는 배정 기준값(PlanningRules)의 기준 근무 시간과 같다: 오전 05~12시, 오후 12~19시.
    """

    am_start: int = 300
    am_end: int = 720
    pm_start: int = 720
    pm_end: int = 1140
    contactless_intake_deadline: int = 1140
    # ③과 맞춘 임시 여유. 앞 업무가 끝난 뒤 한 번만 더하며 0분으로도 비교할 수 있다.
    min_gap_minutes: int = 10
    min_start_gap_minutes: int = 0
    full_lot_buffer_minutes: int = 10
    contactless_release_lead_minutes: int = 30
    # 입고는 현장 설명, 동영상, 차고지 사진까지 포함한 전체 시간이다.
    intake_t1: int = 20
    intake_t2: int = 25
    release_t1: int = 12
    release_t2: int = 15
    preparation: int = 5
    lot_full: bool = False
    yard_shuttle: int = 30
    yard_shuttle_t2: int = 35
    yard_enabled: bool = True
    before_board: int = 0
    after_board: int = 10  # 터미널 간 셔틀 하차 후 약속 장소까지 도보
    allow_special: bool = True  # 국제업무단지 종착편도 T1에 정차한다.
    return_home: bool = True
    congested: bool = False

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if name in {
                "lot_full",
                "yard_enabled",
                "return_home",
                "congested",
                "allow_special",
            }:
                if type(value) is not bool:
                    raise ValueError("참·거짓 조건 확인")
            elif type(value) is not int or value < 0:
                raise ValueError("시간은 0 이상의 정수 분이어야 합니다")
        if not (
            0 <= self.am_start < self.am_end <= self.pm_start < self.pm_end <= 1440
        ):
            raise ValueError("근무조 시각과 순서를 확인하세요")
        if self.contactless_intake_deadline > 1440:
            raise ValueError("비대면 회수 마감은 업무일 24:00까지입니다")
        if self.preparation > 5 or self.full_lot_buffer_minutes > 10:
            raise ValueError(
                "출고 준비는 최대 5분, 단기주차장 만차 지연은 최대 10분입니다"
            )
        if (
            min(
                self.intake_t1,
                self.intake_t2,
                self.release_t1,
                self.release_t2,
                self.yard_shuttle,
                self.yard_shuttle_t2,
            )
            < 1
        ):
            raise ValueError("이동 시간 누락")

    @property
    def lot_delay(self) -> int:
        return self.full_lot_buffer_minutes if self.lot_full else 0

    def shift_hours(self, shift: str) -> tuple[int, int]:
        """근무조의 시작과 종료 시각."""
        return {
            "FULL": (self.am_start, self.pm_end),
            "AM": (self.am_start, self.am_end),
            "PM": (self.pm_start, self.pm_end),
        }[shift]

    def busy(self) -> TravelRules:
        """평소 소요 시간에 현장 혼잡 증가분을 한 번만 적용한다."""
        if self.congested:
            return self
        return replace(
            self,
            congested=True,
            intake_t1=self.intake_t1 + 5,
            intake_t2=self.intake_t2 + 5,
            release_t1=self.release_t1 + 3,
            release_t2=self.release_t2 + 5,
            yard_shuttle=self.yard_shuttle + 10,
            yard_shuttle_t2=self.yard_shuttle_t2 + 10,
        )

    def yard_minutes(self, terminal: str) -> int:
        return self.yard_shuttle if terminal == "T1" else self.yard_shuttle_t2

    def company_minutes(self, terminal: str) -> int:
        if terminal == "T1":
            return 15 if self.congested else 12
        return 20 if self.congested else 15


@dataclass(frozen=True, slots=True)
class Timetable:
    """터미널 간 출발표. 국제업무단지 종착편은 제외 비교를 위해 따로 보관한다."""

    t1_t2: tuple[int, ...]
    t2_t1: tuple[int, ...]
    version: str
    offsets: tuple[int, int] = (17, 20)
    marked_t2_t1: tuple[int, ...] = ()


class CompanyTrip(NamedTuple):
    """차량 한 대의 편도 운행. 같은 운행을 예약한 기사 수로 잔여 좌석을 계산한다."""

    vehicle: str
    owner: str
    origin: str
    destination: str
    depart: int
    arrive: int


class Move(NamedTuple):
    """arrive는 도보까지 마친 시각이다. 회사차를 타면 해당 운행 번호를 seat에 남긴다."""

    origin: str
    destination: str
    ready: int
    depart: int
    arrive: int
    mode: str
    seat: int | None = None


class Step(NamedTuple):
    """업무 시작 전 이동과 고객 차량을 맡는 구간 한 건."""

    job: RouteJob
    start: int
    reach: int
    end: int
    transfer: Move


@dataclass(frozen=True, slots=True)
class Route:
    """기사 한 명의 업무 순서, 마지막 복귀와 사용한 회사차 운행 번호."""

    steps: tuple[Step, ...] = ()
    home: Move | None = None
    seats: tuple[int, ...] = ()
    error: str = ""
    pending_home: str = ""


@dataclass(frozen=True, slots=True)
class Cover:
    """전체 예약을 나눈 경로와 마감 등을 지키지 못해 뺀 건."""

    paths: tuple[Route, ...]
    missed: tuple[tuple[str, str], ...]
    fixed_lower_bound: int
    buffer: int


@dataclass(frozen=True, slots=True)
class DriverWindow:
    """공통 출근 정보에 시작·종료, 출근지와 기사의 개인별 이동 기준을 적용한 값."""

    driver_id: str
    shift: str
    start: int
    end: int
    location: str
    rules: TravelRules

    def __post_init__(self) -> None:
        if not self.start < self.end or self.location not in ("G", "T1", "T2"):
            raise ValueError("근무 시작·종료와 출근지 확인")
        first, last = self.rules.shift_hours(self.shift)
        if self.shift != "FULL" and not first <= self.start < self.end <= last:
            raise ValueError("오전·오후 근무 범위 초과")

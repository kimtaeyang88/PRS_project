"""기사 배정 흐름 테스트용 작은 샘플 (코드로 만든 데이터, 로컬 더미 파일에 의존하지 않음)

날짜 2026-12-30(KST), 가맹점 CO1.
"""

from datetime import date

from langgraph.checkpoint.memory import InMemorySaver

from features.driver.application.dispatch import DispatchRequest, DispatchTrigger
from features.driver.application.recommendation.service import RecommendationService
from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import (
    ConfirmedAssignment,
    Driver,
    DriverAvailability,
)
from features.driver.domain.enums import AssignmentStatus, Leg, Shift, Terminal
from features.driver.domain.headcount.models import TravelRules
from features.driver.domain.headcount.timetable import timetable
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.infrastructure.langgraph.engine import LangGraphDispatchEngine
from features.driver.infrastructure.langgraph.graph import build_dispatch_graph
from features.driver.infrastructure.langgraph.recommendation.checkpoint import (
    create_serializer,
)
from tests.features.driver.recommendation_samples import at

DAY = date(2026, 12, 30)
COMPANY = "CO1"

OUT = JobKey("OUT", Leg.RELEASE)
A = JobKey("A", Leg.INTAKE)
B = JobKey("B", Leg.INTAKE)
Z = JobKey("Z", Leg.INTAKE)


def job(key: JobKey, hour: int, minute: int = 0, terminal=Terminal.T1) -> DriverJob:
    return DriverJob(key.reservation_id, key.leg, terminal, at(hour, minute))


class FakeStore:
    """
    기사 / 배정 / 작업 저장소를 한 객체로 흉내 낸 메모리 저장소

    배정 저장은 이번 흐름에서 하지 않으므로 save_all을 부르면 실패한다.
    """

    def __init__(self, jobs=(), availability=(), assignments=()) -> None:
        self.jobs = list(jobs)
        self.availability = list(availability)
        self.assignments = list(assignments)
        self.roster = {a.driver_id for a in availability}
        self.job_reads = 0
        self.availability_reads = 0

    async def list_jobs(self, company_id, work_date):
        self.job_reads += 1
        return list(self.jobs) if (company_id, work_date) == (COMPANY, DAY) else []

    async def list_drivers(self, company_id):
        return [Driver(d, "이름") for d in sorted(self.roster)]

    async def add_drivers(self, company_id, drivers):
        raise AssertionError("기사 등록은 흐름이 하지 않는다")

    async def list_availability(self, company_id, work_date):
        self.availability_reads += 1
        return list(self.availability)

    async def save_availability(self, company_id, work_date, availability):
        raise AssertionError("근무표 저장은 흐름이 하지 않는다")

    async def list_by_date(self, company_id, work_date):
        return list(self.assignments) if work_date == DAY else []

    async def save_all(self, company_id, work_date, assignments):
        raise AssertionError("배정 저장은 이번 흐름이 하지 않는다")


def saved(job_key: JobKey, driver_id: str, start, end, status=AssignmentStatus.PENDING):
    """저장소에 이미 있는 배정"""
    detail = ConfirmedAssignment(
        driver_id, Terminal.T1, BusyInterval(job_key, start, end)
    )
    return Assignment(f"S-{job_key.reservation_id}", detail, "M1", status)


def drivers(*ids: str, shift=Shift.ALL_DAY) -> list[DriverAvailability]:
    return [DriverAvailability(d, True, shift) for d in ids]


def car_store() -> FakeStore:
    """D1 한 명 : 09:00 출고 뒤 10:05 입고 → 한 기사로는 둘 다 못 가고 회사 차량이면 A가 가능"""
    return FakeStore(
        jobs=[job(OUT, 9), job(A, 10, 5)],
        availability=drivers("D1"),
    )


def plain_store() -> FakeStore:
    """D1, D2, D3 : A, B 09:00 → 회사 차량 제안 없이 끝"""
    return FakeStore(
        jobs=[job(A, 9), job(B, 9)], availability=drivers("D1", "D2", "D3")
    )


def request(run_id="run-1", trigger=DispatchTrigger.DAY_AHEAD, **kwargs):
    return DispatchRequest(run_id, COMPANY, DAY, trigger, **kwargs)


def create_graph(store: FakeStore, adjuster=None, saver=None):
    """저장소를 세 곳에 모두 쓰는 기사 배정 그래프 (AI 조정은 adjuster를 줄 때만)"""
    return build_dispatch_graph(
        drivers=store,
        assignments=store,
        jobs=store,
        travel_rules=TravelRules(),
        timetable=timetable(),
        make_service=lambda rules: RecommendationService(rules, adjuster),
        checkpointer=saver or InMemorySaver(serde=create_serializer()),
    )


def create_engine(store: FakeStore, adjuster=None, saver=None):
    return LangGraphDispatchEngine(create_graph(store, adjuster, saver))

"""에이전트 3 테스트에 쓰는 가짜 데이터 (에이전트 2의 결과를 흉내 낸 명단 포함)"""

from datetime import datetime, timedelta, timezone

from features.driver.application.recommendation.results import RecommendationInput
from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Leg, Terminal
from features.driver.domain.job import DriverJob, JobKey
from features.driver.domain.selection.selection import JobCandidates
from features.driver.domain.service.adjustment import DriverChoice

KST = timezone(timedelta(hours=9))
A = JobKey("A", Leg.INTAKE)
B = JobKey("B", Leg.INTAKE)
OUT = JobKey("OUT", Leg.RELEASE)


def at(hour, minute=0):
    return datetime(2026, 12, 30, hour, minute, tzinfo=KST)


def job(key, scheduled_at):
    return DriverJob(key.reservation_id, key.leg, Terminal.T1, scheduled_at)


def sample_input():
    """A 09:00은 D1, D2, D3, B 09:00은 D2만 갈 수 있음 → 규칙 추천은 A에 D1, B에 D2"""
    return RecommendationInput(
        jobs=(job(A, at(9)), job(B, at(9))),
        candidates=(JobCandidates(A, ("D1", "D2", "D3")), JobCandidates(B, ("D2",))),
        drivers=tuple(DriverAvailability(d, True) for d in ("D1", "D2", "D3")),
    )


def one_driver_input(*jobs):
    """D1 한 명이 모든 작업의 후보인 경우"""
    return RecommendationInput(
        jobs=jobs,
        candidates=tuple(JobCandidates(j.key, ("D1",)) for j in jobs),
        drivers=(DriverAvailability("D1", True),),
    )


def chain_input():
    """D1 한 명 : 09:00 출고 뒤 09:30 입고 → 묶어야만 둘 다 가능"""
    return one_driver_input(job(OUT, at(9)), job(A, at(9, 30)))


def car_input():
    """D1 한 명 : 09:00 출고 뒤 10:05 입고 → 묶을 수 없고 회사 차량이면 가능"""
    return one_driver_input(job(OUT, at(9)), job(A, at(10, 5)))


def drivers_of(plan):
    return {
        r.assignment.interval.job_key.reservation_id: r.assignment.driver_id
        for r in plan.recommendations
    }


class FakeAdjuster:
    """정해 둔 답을 차례로 돌려주는 가짜 AI (예외를 넣으면 그 오류를 냄)"""

    def __init__(self, *answers):
        self._answers = list(answers)
        self.received_problems = []
        self.received_jobs = []

    async def adjust(self, plan, candidates, problems):
        self.received_problems.append(tuple(problems))
        self.received_jobs.append(tuple(c.job_key for c in candidates))
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


GOOD_CHANGE = [DriverChoice(A, "D3", "일을 나누기 위해 변경")]  # 규칙에 맞음
BAD_CHANGE = [DriverChoice(A, "D2", "잘못된 변경")]  # D2는 같은 시각에 B를 맡음

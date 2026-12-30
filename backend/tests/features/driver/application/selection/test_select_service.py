"""run_selection(요청 검증 → 저장소 조회 → 입력 검증 → 선별 → 넘김 데이터) 확인.

저장소는 포트를 흉내 낸 가짜(in-memory)로 만든다. 날짜 2027-01-05(KST), 가맹점 AA.

기본 규칙으로 손계산한 기준값 (같은 터미널 T1 간격 10분, 입고 T1은 약속 25분 전 출발·점유 50분,
출고 T1은 20분 전 출발·점유 40분):
  작업 J1 입고 T1 약속 10:00 → 점유 09:35~10:25
  작업 J2 출고 T1 약속 11:00 → 점유 10:40~11:20
  작업 J3 입고 T1 약속 14:00 → 점유 13:35~14:25
  근무: D1·D2 구간 05~19, D3 구간 13~19
  확정(다른 작업): D1 T1 09:00~09:30, D2 T1 11:20~12:00
  J1: D1 불가(09:30+10=09:40 > 출발 09:35), D2 가능(10:25+10=10:35 <= 11:20), D3 불가(출발 09:35가 13시 전) → (D2)
  J2: D1 가능(09:30+10=09:40 <= 10:40), D2 불가(11:20+10 > 11:20, 12:00+10 > 10:40), D3 불가 → (D1)
  J3: D1·D2·D3 모두 가능(확정 일정이 모두 한참 앞) → (D1, D2, D3)
"""

import asyncio
import json
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import TestCase, skipUnless

from features.driver.application.selection.handoff import (
    InputIssue,
    IssueCode,
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.application.selection.select_service import run_selection
from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import (
    ConfirmedAssignment,
    Driver,
    DriverAvailability,
    WorkWindow,
)
from features.driver.domain.enums import AssignmentStatus, Leg, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.selection import JobCandidates, select_candidates
from features.driver.infrastructure.json_store import JsonStore

KST = timezone(timedelta(hours=9))
DAY = date(2027, 1, 5)
FIXTURES = Path(__file__).resolve().parents[4] / "fixtures" / "driver"

NAME = "홍길동"
PHONE = "010-1234-5678"


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 5, hour, minute, tzinfo=KST)


class FakeDrivers:
    def __init__(self, availability, error=None, roster=None, roster_error=None):
        self._availability = availability
        self._error = error
        self._roster = [Driver("D1", NAME, PHONE)] if roster is None else roster
        self._roster_error = roster_error
        self.calls = []
        self.roster_calls = []

    async def list_drivers(self, company_id):
        self.roster_calls.append(company_id)
        if self._roster_error:
            raise self._roster_error
        return list(self._roster)

    async def add_drivers(self, company_id, drivers):
        raise NotImplementedError

    async def list_availability(self, company_id, work_date):
        self.calls.append((company_id, work_date))
        if self._error:
            raise self._error
        return list(self._availability)

    async def save_availability(self, company_id, work_date, availability):
        raise NotImplementedError


class FakeAssignments:
    def __init__(self, assignments):
        self._assignments = assignments
        self.calls = []

    async def list_by_date(self, company_id, work_date):
        self.calls.append((company_id, work_date))
        return list(self._assignments) if work_date == DAY else []

    async def save_all(self, company_id, work_date, assignments):
        raise NotImplementedError


class FakeJobs:
    def __init__(self, jobs, error=None):
        self._jobs = jobs
        self._error = error
        self.calls = []

    async def list_jobs(self, company_id, work_date):
        self.calls.append((company_id, work_date))
        if self._error:
            raise self._error
        return list(self._jobs)


def window(start_hour, end_hour):
    return (WorkWindow(at(start_hour), at(end_hour)),)


def confirmed(assignment_id, driver_id, start, end):
    interval = BusyInterval(JobKey(f"OLD-{assignment_id}", Leg.RELEASE), start, end)
    return Assignment(
        assignment_id,
        ConfirmedAssignment(driver_id, Terminal.T1, interval),
        "M1",
        AssignmentStatus.PENDING,
    )


def own(assignment_id, driver_id, job_key, start, end):
    """작업 job_key 자신의 활성 배정 (재선별 때 간격 판정에서 빠지는 대상)"""
    interval = BusyInterval(job_key, start, end)
    return Assignment(
        assignment_id,
        ConfirmedAssignment(driver_id, Terminal.T1, interval),
        "M1",
        AssignmentStatus.PENDING,
    )


J1 = DriverJob("R1", Leg.INTAKE, Terminal.T1, at(10))
J2 = DriverJob("R2", Leg.RELEASE, Terminal.T1, at(11))
J3 = DriverJob("R3", Leg.INTAKE, Terminal.T1, at(14))

AVAILABILITY = [
    DriverAvailability("D1", True, work_windows=window(5, 19)),
    DriverAvailability("D2", True, work_windows=window(5, 19)),
    DriverAvailability("D3", True, work_windows=window(13, 19)),
]
SAVED = [
    confirmed("A1", "D1", at(9, 0), at(9, 30)),
    confirmed("A2", "D2", at(11, 20), at(12, 0)),
]


def run(
    request=None,
    *,
    availability=AVAILABILITY,
    saved=SAVED,
    jobs=(J1, J2, J3),
    rules=None,
    drivers_error=None,
    jobs_error=None,
    roster=None,
    roster_error=None,
):
    request = request or SelectionRequest("AA", DAY)
    stores = (
        FakeDrivers(availability, drivers_error, roster, roster_error),
        FakeAssignments(saved),
        FakeJobs(jobs, jobs_error),
    )
    handoff = asyncio.run(run_selection(request, *stores, rules))
    return handoff, stores


def candidates_of(handoff):
    return {c.job_key: c.driver_ids for c in handoff.candidates}


class RunSelectionOkTest(TestCase):
    def test_정상이면_오류_없이_손계산_후보를_돌려준다(self):
        handoff, _ = run()

        self.assertTrue(handoff.ok)
        self.assertEqual(handoff.errors, ())
        self.assertEqual(
            handoff.candidates,
            (
                JobCandidates(J1.key, ("D2",)),
                JobCandidates(J2.key, ("D1",)),
                JobCandidates(J3.key, ("D1", "D2", "D3")),
            ),
        )
        self.assertEqual(handoff.available_count, 3)
        self.assertEqual(handoff.unassignable_keys, ())
        self.assertEqual((handoff.company_id, handoff.work_date), ("AA", DAY))

    def test_같은_입력의_select_candidates_결과와_같다(self):
        handoff, _ = run()
        expected = select_candidates(
            [J1, J2, J3],
            AVAILABILITY,
            PlanningRules(),
            [a.detail for a in SAVED],
        )

        self.assertEqual(handoff.candidates, expected.candidates)
        self.assertEqual(handoff.available_count, expected.available_count)
        self.assertEqual(handoff.unassignable_keys, expected.unassignable_keys)

    def test_근무표에_근무_구간이_남아_있다(self):
        handoff, _ = run()

        self.assertEqual(handoff.availability, tuple(AVAILABILITY))
        self.assertEqual(handoff.availability[0].work_windows, window(5, 19))
        self.assertEqual(handoff.availability[2].work_windows, window(13, 19))

    def test_근무_구간이_없는_출근_기사는_shift_기준_시간으로_일한다(self):
        rows = [*AVAILABILITY, DriverAvailability("D4", True)]
        handoff, _ = run(availability=rows)

        # 구간이 비어 있어도 결근으로 바꾸지 않는다 (종일 기준 05~19시가 구간 하나)
        self.assertEqual(handoff.availability[3], DriverAvailability("D4", True))
        self.assertEqual(handoff.available_count, 4)

    def test_가맹점과_날짜로_저장소_세_곳을_조회한다(self):
        _, (drivers, assignments, jobs) = run()

        self.assertEqual(drivers.calls, [("AA", DAY)])
        self.assertEqual(jobs.calls, [("AA", DAY)])
        self.assertIn(("AA", DAY), assignments.calls)

    def test_제외_기사는_후보에서_빠지고_결과에_남는다(self):
        # D1 제외: J1 (D2) / J2 가능 기사 없음 / J3 (D2, D3)
        request = SelectionRequest("AA", DAY, excluded_driver_ids=frozenset({"D1"}))
        handoff, _ = run(request)

        self.assertTrue(handoff.ok)
        self.assertEqual(
            handoff.candidates,
            (
                JobCandidates(J1.key, ("D2",)),
                JobCandidates(J2.key, ()),
                JobCandidates(J3.key, ("D2", "D3")),
            ),
        )
        self.assertEqual(handoff.unassignable_keys, (J2.key,))
        self.assertEqual(handoff.available_count, 2)
        self.assertEqual(handoff.excluded_driver_ids, frozenset({"D1"}))

    def test_근무표에_있는_결근_기사도_제외할_수_있다(self):
        rows = [*AVAILABILITY, DriverAvailability("D4", False)]
        request = SelectionRequest("AA", DAY, excluded_driver_ids=frozenset({"D4"}))
        handoff, _ = run(request, availability=rows)

        self.assertTrue(handoff.ok)

    def test_기사_명단에_있고_근무표_행이_없는_기사를_제외해도_오류가_아니다(self):
        # D1은 명단에만 있음 (근무표는 D2, D3). 제외해도 D1은 어차피 후보가 아님
        # D2: J1 가능(10:25+10=10:35 <= 11:20), J2 불가(11:20 일정이 J2 끝과 겹침), J3 가능(12:00+10 <= 13:35)
        # D3: 근무 13~19라 J3만 가능(출발 13:35)
        rows = [AVAILABILITY[1], AVAILABILITY[2]]
        request = SelectionRequest("AA", DAY, excluded_driver_ids=frozenset({"D1"}))
        handoff, (drivers, _, _) = run(request, availability=rows)

        self.assertTrue(handoff.ok)
        self.assertEqual(
            handoff.candidates,
            (
                JobCandidates(J1.key, ("D2",)),
                JobCandidates(J2.key, ()),
                JobCandidates(J3.key, ("D2", "D3")),
            ),
        )
        self.assertEqual(handoff.available_count, 2)
        self.assertEqual(handoff.excluded_driver_ids, frozenset({"D1"}))
        self.assertEqual(drivers.roster_calls, ["AA"])

    def test_근무표가_비어_있어도_명단에_있는_제외_기사는_오류가_아니다(self):
        request = SelectionRequest("AA", DAY, excluded_driver_ids=frozenset({"D1"}))
        handoff, _ = run(request, availability=[])

        self.assertTrue(handoff.ok)
        self.assertEqual(handoff.available_count, 0)
        self.assertEqual(handoff.unassignable_keys, (J1.key, J2.key, J3.key))

    def test_제외_기사가_모두_근무표에_있거나_제외가_없으면_명단을_조회하지_않는다(
        self,
    ):
        for excluded in (frozenset({"D1"}), frozenset()):
            with self.subTest(excluded=excluded):
                request = SelectionRequest("AA", DAY, excluded_driver_ids=excluded)
                handoff, (drivers, _, _) = run(request)

                self.assertTrue(handoff.ok)
                self.assertEqual(drivers.roster_calls, [])

    def test_기준값을_바꿔_줄_수_있다(self):
        # 간격 61분: J1(입고 T1 출발 09:30, 복귀 10:20)의 D2는 10:20+61=11:21 > 11:20이라 불가(60분이면 11:20로 딱 맞아 가능), D1은 그대로 불가 → 가능한 기사 없음
        handoff, _ = run(rules=PlanningRules(min_gap_minutes=61))

        self.assertEqual(candidates_of(handoff)[J1.key], ())
        self.assertIn(J1.key, handoff.unassignable_keys)

    def test_작업이_없으면_빈_후보로_정상이다(self):
        handoff, _ = run(jobs=())

        self.assertTrue(handoff.ok)
        self.assertEqual(handoff.candidates, ())
        self.assertEqual(handoff.available_count, 3)


class ReselectionTest(TestCase):
    def test_재선별_대상_두_건만_결과에_나온다(self):
        request = SelectionRequest(
            "AA", DAY, target_job_keys=frozenset({J2.key, J1.key})
        )
        handoff, _ = run(request)

        self.assertTrue(handoff.ok)
        # 대상을 어떤 순서로 주든 그날 작업 목록의 순서를 따른다
        self.assertEqual(
            handoff.candidates,
            (JobCandidates(J1.key, ("D2",)), JobCandidates(J2.key, ("D1",))),
        )

    def test_다른_작업의_확정_일정이_간격_판정에_반영된다(self):
        # 확정 일정이 없으면 J1은 D1도 가능 (09:35~10:25, 앞뒤 일정 없음)
        request = SelectionRequest("AA", DAY, target_job_keys=frozenset({J1.key}))
        with_saved, _ = run(request)
        without_saved, _ = run(request, saved=[])

        self.assertEqual(candidates_of(with_saved), {J1.key: ("D2",)})
        self.assertEqual(candidates_of(without_saved), {J1.key: ("D1", "D2")})

    def test_재선별_결과가_전체_선별의_같은_작업_결과와_같다(self):
        full, _ = run()
        request = SelectionRequest("AA", DAY, target_job_keys=frozenset({J1.key}))
        part, _ = run(request)

        self.assertEqual(part.candidates[0], full.candidates[0])

    def test_재선별에도_근무표는_전부_넘긴다(self):
        request = SelectionRequest("AA", DAY, target_job_keys=frozenset({J3.key}))
        handoff, _ = run(request)

        self.assertEqual(handoff.availability, tuple(AVAILABILITY))
        self.assertEqual(handoff.available_count, 3)

    # 자기 배정: D1이 R1(J1)을 활성 배정으로 맡고 있음 (J1 점유 09:35~10:25)
    # 다른 확정 일정은 D2의 R-OLD(11:20~12:00)만 둠
    def own_saved(self):
        return [
            own("A3", "D1", J1.key, at(9, 35), at(10, 25)),
            confirmed("A2", "D2", at(11, 20), at(12, 0)),
        ]

    def test_재선별하면_대상_작업을_지금_맡은_기사도_후보에_남는다(self):
        # 자기 배정을 빼면 D1은 확정 일정이 없어 J1 가능, D2는 10:25+10=10:35 <= 11:20이라 가능, D3는 근무 13시부터라 불가
        request = SelectionRequest("AA", DAY, target_job_keys=frozenset({J1.key}))
        handoff, _ = run(request, saved=self.own_saved())

        self.assertEqual(candidates_of(handoff), {J1.key: ("D1", "D2")})

    def test_전체_선별도_자기_배정은_간격_판정에서_빠진다(self):
        # 선별하는 작업은 J1·J2·J3 전부라 D1의 J1 배정(09:35~10:25)이 빠짐. 남는 확정 일정은 D2의 11:20~12:00뿐
        # J1(09:35~10:25): D1 일정 없음 가능, D2는 10:25+10=10:35 <= 11:20 가능, D3 근무 13시부터라 불가 → (D1, D2)
        # J2(10:40~11:20): D1 일정 없음 가능, D2는 11:20 일정과 겹쳐 불가 → (D1)
        # J3(13:35~14:25): 확정 일정이 모두 한참 앞 → (D1, D2, D3)
        handoff, _ = run(saved=self.own_saved())

        self.assertEqual(
            candidates_of(handoff),
            {
                J1.key: ("D1", "D2"),
                J2.key: ("D1",),
                J3.key: ("D1", "D2", "D3"),
            },
        )

    def test_전체_선별은_선별하는_모든_작업의_자기_배정을_뺀다(self):
        # J1 배정을 09:35~10:35로 두면 자기 배정을 빼기 전에는 D1이 J2(출발 10:40)에 불가(10:35+10=10:45 > 10:40)
        # 전체 선별은 J1도 선별 대상이라 이 배정이 빠져 J2도 (D1, D2)
        # (J2만 재선별하면 J1은 대상이 아니라 배정이 남아 (D2) — 재선별 테스트에서 확인)
        saved = [own("A3", "D1", J1.key, at(9, 35), at(10, 35))]
        full, _ = run(saved=saved)

        self.assertEqual(
            candidates_of(full),
            {
                J1.key: ("D1", "D2"),
                J2.key: ("D1", "D2"),
                J3.key: ("D1", "D2", "D3"),
            },
        )

    def test_전체_선별도_그날_작업이_아닌_확정_일정은_간격_판정에_남는다(self):
        # D1의 다른 예약 일정 09:00~09:30(그날 작업 목록에 없음)은 그대로 씀: J1 출발 09:35 < 09:30+10 → D1 불가
        saved = [confirmed("A1", "D1", at(9, 0), at(9, 30))]
        handoff, _ = run(saved=saved)

        self.assertEqual(candidates_of(handoff)[J1.key], ("D2",))

    def test_재선별해도_대상이_아닌_작업의_자기_배정은_간격_판정에_남는다(self):
        # D1의 J1 배정을 09:35~10:35로 두면 J2(출발 10:40)는 10:35+10=10:45 > 10:40이라 D1 불가
        # J2 재선별: D1 불가, D2 가능(확정 일정 없음), D3 근무 13시부터라 불가 → (D2)
        # J1 재선별: 자기 배정을 빼서 D1 가능, D2 가능 → (D1, D2)
        saved = [own("A3", "D1", J1.key, at(9, 35), at(10, 35))]
        only_j2 = SelectionRequest("AA", DAY, target_job_keys=frozenset({J2.key}))
        only_j1 = SelectionRequest("AA", DAY, target_job_keys=frozenset({J1.key}))

        self.assertEqual(candidates_of(run(only_j2, saved=saved)[0]), {J2.key: ("D2",)})
        self.assertEqual(
            candidates_of(run(only_j1, saved=saved)[0]), {J1.key: ("D1", "D2")}
        )

    def test_재선별해도_같은_기사의_다른_작업_확정_일정은_간격_판정에_남는다(self):
        # D1: 자기 배정(J1) 09:35~10:25 + 다른 작업 일정 09:00~09:30(09:30+10=09:40 > 출발 09:35라 불가)
        # 자기 배정만 빠지므로 D1은 여전히 불가, D2 가능 → (D2)
        saved = [
            own("A3", "D1", J1.key, at(9, 35), at(10, 25)),
            confirmed("A1", "D1", at(9, 0), at(9, 30)),
        ]
        request = SelectionRequest("AA", DAY, target_job_keys=frozenset({J1.key}))
        handoff, _ = run(request, saved=saved)

        self.assertEqual(candidates_of(handoff), {J1.key: ("D2",)})

    def test_여러_작업을_재선별하면_대상의_자기_배정만_모두_빠진다(self):
        # J1·J2를 D1이 맡음(J1 09:35~10:25, J2 10:40~11:20), 다른 확정 일정 없음
        # 둘 다 대상이라 두 배정이 모두 빠져 D1·D2 모두 두 작업에 가능 (D3은 근무 13시부터라 불가)
        saved = [
            own("A3", "D1", J1.key, at(9, 35), at(10, 25)),
            own("A4", "D1", J2.key, at(10, 40), at(11, 20)),
        ]
        request = SelectionRequest(
            "AA", DAY, target_job_keys=frozenset({J1.key, J2.key})
        )
        handoff, _ = run(request, saved=saved)

        self.assertEqual(
            candidates_of(handoff),
            {J1.key: ("D1", "D2"), J2.key: ("D1", "D2")},
        )


class RejectionTest(TestCase):
    def assert_rejected(self, handoff, *codes):
        self.assertFalse(handoff.ok)
        self.assertEqual([e.code for e in handoff.errors], list(codes))
        self.assertEqual(handoff.candidates, ())
        self.assertEqual(handoff.available_count, 0)
        self.assertEqual(handoff.unassignable_keys, ())
        self.assertEqual(handoff.availability, ())
        # 개인정보(이름, 전화번호)가 메시지에 들어가지 않는다
        for error in handoff.errors:
            self.assertNotIn(NAME, error.message)
            self.assertNotIn(PHONE, error.message)

    def test_가맹점_식별자가_빈_값이면_거부한다(self):
        for company_id in ("", "  ", None, 7, " AA", "AA ", "\tAA\n"):
            with self.subTest(company_id=company_id):
                handoff, stores = run(SelectionRequest(company_id, DAY))
                self.assert_rejected(handoff, IssueCode.INVALID_REQUEST)
                self.assertEqual(handoff.errors[0].ref, "company_id")
                # 요청이 잘못이면 저장소를 부르지 않는다
                self.assertEqual([s.calls for s in stores], [[], [], []])

    def test_가맹점_코드_규칙에_맞지_않으면_거부한다(self):
        # 가맹점 코드는 영문 대문자 2자리 (소문자, 3자리, 숫자 포함, 한 자리, 개행)
        for company_id in ("aa", "Aa", "ABC", "A", "A1", "1A", "AA1", "A-", "AA\n"):
            with self.subTest(company_id=company_id):
                handoff, stores = run(SelectionRequest(company_id, DAY))
                self.assert_rejected(handoff, IssueCode.INVALID_REQUEST)
                self.assertEqual(handoff.errors[0].ref, "company_id")
                # 메시지에는 값을 넣지 않고 항목 이름만 적는다
                self.assertNotIn(company_id, handoff.errors[0].message)
                self.assertEqual([s.calls for s in stores], [[], [], []])

    def test_가맹점_코드_규칙에_맞는_값은_통과한다(self):
        for company_id in ("AA", "ZZ", "AZ"):
            with self.subTest(company_id=company_id):
                handoff, _ = run(SelectionRequest(company_id, DAY))
                self.assertTrue(handoff.ok)

    def test_근무일이_날짜가_아니면_거부한다(self):
        for work_date in ("2027-01-05", None, at(9)):
            with self.subTest(work_date=work_date):
                handoff, _ = run(SelectionRequest("AA", work_date))
                self.assert_rejected(handoff, IssueCode.INVALID_REQUEST)
                self.assertEqual(handoff.errors[0].ref, "work_date")

    def test_제외_기사_형식이_틀리면_거부한다(self):
        for excluded in ("D1", frozenset({1}), frozenset({""}), ["D1"], None):
            with self.subTest(excluded=excluded):
                handoff, _ = run(
                    SelectionRequest("AA", DAY, excluded_driver_ids=excluded)
                )
                self.assert_rejected(handoff, IssueCode.INVALID_REQUEST)
                self.assertEqual(handoff.errors[0].ref, "excluded_driver_ids")

    def test_재선별_대상_형식이_틀리면_거부한다(self):
        # 빈 집합은 "전부"로 오해하기 쉬워 거부 (전부는 None)
        for targets in (frozenset(), frozenset({"R1:INTAKE"}), [J1.key]):
            with self.subTest(targets=targets):
                handoff, _ = run(SelectionRequest("AA", DAY, target_job_keys=targets))
                self.assert_rejected(handoff, IssueCode.INVALID_REQUEST)
                self.assertEqual(handoff.errors[0].ref, "target_job_keys")

    def test_요청_오류는_모아서_알린다(self):
        handoff, _ = run(SelectionRequest("", "x"))
        self.assert_rejected(
            handoff, IssueCode.INVALID_REQUEST, IssueCode.INVALID_REQUEST
        )
        self.assertEqual([e.ref for e in handoff.errors], ["company_id", "work_date"])

    def test_저장소가_ValueError를_내면_저장소_메시지_그대로_STORE_ERROR다(self):
        message = "driver_jobs.json 3행 scheduled_at: 시간대가 없는 시각입니다"
        handoff, _ = run(jobs_error=ValueError(message))

        self.assert_rejected(handoff, IssueCode.STORE_ERROR)
        self.assertEqual(handoff.errors[0].message, message)

    def test_저장소가_FileNotFoundError를_내면_STORE_ERROR다(self):
        handoff, _ = run(drivers_error=FileNotFoundError("driver_availability.json"))

        self.assert_rejected(handoff, IssueCode.STORE_ERROR)
        self.assertIn("driver_availability.json", handoff.errors[0].message)

    def test_저장소의_그_밖의_예외는_그대로_나간다(self):
        # ValueError / FileNotFoundError만 입력 오류로 본다 (프로그램 결함은 숨기지 않음)
        with self.assertRaises(RuntimeError):
            run(jobs_error=RuntimeError("연결 끊김"))

    def test_작업_약속_시각에_시간대가_없으면_거부한다(self):
        naive = DriverJob("R9", Leg.INTAKE, Terminal.T1, datetime(2027, 1, 5, 10, 0))
        handoff, _ = run(jobs=(J1, naive))

        self.assert_rejected(handoff, IssueCode.NAIVE_TIME)
        self.assertEqual(handoff.errors[0].ref, "R9:INTAKE")

    def test_확정_일정에_시간대가_없는_시각이_있으면_거부한다(self):
        naive = confirmed("A9", "D1", datetime(2027, 1, 5, 9), datetime(2027, 1, 5, 10))
        handoff, _ = run(saved=[naive])

        self.assert_rejected(handoff, IssueCode.NAIVE_TIME)
        self.assertIn("D1", handoff.errors[0].message)
        self.assertEqual(handoff.errors[0].ref, "OLD-A9:RELEASE")

    def test_같은_작업_키가_두_번_있으면_거부한다(self):
        twin = DriverJob("R1", Leg.INTAKE, Terminal.T2, at(15))
        handoff, _ = run(jobs=(J1, J2, twin))

        self.assert_rejected(handoff, IssueCode.DUPLICATE_JOB)
        self.assertEqual(handoff.errors[0].ref, "R1:INTAKE")

    def test_같은_예약의_입고와_출고는_중복이_아니다(self):
        both = DriverJob("R1", Leg.RELEASE, Terminal.T1, at(15))
        handoff, _ = run(jobs=(J1, both))

        self.assertTrue(handoff.ok)

    def test_같은_기사의_근무표_행이_두_번_이상_있으면_거부한다(self):
        # D1 2행, D2 3행, D3 1행 → D1·D2만 기사 id 순으로 거부 (available_count가 2배가 되는 것을 막음)
        rows = [
            AVAILABILITY[0],
            DriverAvailability("D1", False),
            AVAILABILITY[1],
            AVAILABILITY[1],
            AVAILABILITY[1],
            AVAILABILITY[2],
        ]
        handoff, _ = run(availability=rows)

        self.assert_rejected(
            handoff,
            IssueCode.DUPLICATE_AVAILABILITY,
            IssueCode.DUPLICATE_AVAILABILITY,
        )
        self.assertEqual([e.ref for e in handoff.errors], ["D1", "D2"])
        self.assertIn("2번", handoff.errors[0].message)
        self.assertIn("3번", handoff.errors[1].message)

    def test_재선별_대상이_그날_작업에_없으면_거부한다(self):
        missing = JobKey("R9", Leg.INTAKE)
        request = SelectionRequest(
            "AA", DAY, target_job_keys=frozenset({J1.key, missing})
        )
        handoff, _ = run(request)

        self.assert_rejected(handoff, IssueCode.UNKNOWN_TARGET_JOB)
        self.assertEqual(handoff.errors[0].ref, "R9:INTAKE")

    def test_제외_기사가_근무표에_없으면_거부한다(self):
        request = SelectionRequest(
            "AA", DAY, excluded_driver_ids=frozenset({"D1", "D9"})
        )
        handoff, _ = run(request)

        self.assert_rejected(handoff, IssueCode.UNKNOWN_EXCLUDED_DRIVER)
        self.assertEqual(handoff.errors[0].ref, "D9")

    def test_기사_명단에도_없는_제외_기사는_명단에_있는_기사와_함께_줘도_그_기사만_거부한다(
        self,
    ):
        # 명단 D1·D2, 근무표 D1~D3: D4는 어디에도 없음 (D2는 명단에 있고 근무표 행이 없어도 오류 아님)
        roster = [Driver("D1", NAME, PHONE), Driver("D2", NAME, PHONE)]
        rows = [AVAILABILITY[0], AVAILABILITY[2]]
        request = SelectionRequest(
            "AA", DAY, excluded_driver_ids=frozenset({"D2", "D4"})
        )
        handoff, _ = run(request, availability=rows, roster=roster)

        self.assert_rejected(handoff, IssueCode.UNKNOWN_EXCLUDED_DRIVER)
        self.assertEqual([e.ref for e in handoff.errors], ["D4"])

    def test_명단이_비어_있고_근무표에도_없으면_제외_기사는_거부한다(self):
        request = SelectionRequest("AA", DAY, excluded_driver_ids=frozenset({"D1"}))
        handoff, _ = run(request, availability=[], roster=[])

        self.assert_rejected(handoff, IssueCode.UNKNOWN_EXCLUDED_DRIVER)
        self.assertEqual(handoff.errors[0].ref, "D1")

    def test_기사_명단_조회가_ValueError를_내면_STORE_ERROR다(self):
        message = "drivers.json 2행 driver_id: 빈 값입니다"
        request = SelectionRequest("AA", DAY, excluded_driver_ids=frozenset({"D9"}))
        handoff, _ = run(request, roster_error=ValueError(message))

        self.assert_rejected(handoff, IssueCode.STORE_ERROR)
        self.assertEqual(handoff.errors[0].message, message)

    def test_기사_명단_조회가_FileNotFoundError를_내면_STORE_ERROR다(self):
        request = SelectionRequest("AA", DAY, excluded_driver_ids=frozenset({"D9"}))
        handoff, _ = run(request, roster_error=FileNotFoundError("drivers.json"))

        self.assert_rejected(handoff, IssueCode.STORE_ERROR)
        self.assertIn("drivers.json", handoff.errors[0].message)

    def test_기사_명단_조회의_그_밖의_예외는_그대로_나간다(self):
        request = SelectionRequest("AA", DAY, excluded_driver_ids=frozenset({"D9"}))

        with self.assertRaises(RuntimeError):
            run(request, roster_error=RuntimeError("연결 끊김"))

    def test_입력_오류가_여럿이면_모아서_알리고_선별하지_않는다(self):
        naive = DriverJob("R9", Leg.INTAKE, Terminal.T1, datetime(2027, 1, 5, 10, 0))
        request = SelectionRequest(
            "AA",
            DAY,
            excluded_driver_ids=frozenset({"D9"}),
            target_job_keys=frozenset({JobKey("R8", Leg.INTAKE)}),
        )
        handoff, _ = run(request, jobs=(J1, J1, naive))

        self.assert_rejected(
            handoff,
            IssueCode.NAIVE_TIME,
            IssueCode.DUPLICATE_JOB,
            IssueCode.UNKNOWN_TARGET_JOB,
            IssueCode.UNKNOWN_EXCLUDED_DRIVER,
        )
        self.assertEqual(
            [e.ref for e in handoff.errors],
            ["R9:INTAKE", "R1:INTAKE", "R8:INTAKE", "D9"],
        )

    def test_오류가_있어도_예외는_나오지_않는다(self):
        # 위 거부 사례를 한 번 더 모아서 서비스 밖으로 예외가 나오는지만 본다
        cases = [
            SelectionRequest(None, None),
            SelectionRequest("AA", DAY, excluded_driver_ids=frozenset({"D9"})),
            SelectionRequest(
                "AA", DAY, target_job_keys=frozenset({JobKey("R9", Leg.RELEASE)})
            ),
        ]
        for request in cases:
            with self.subTest(request=request):
                handoff, _ = run(request)
                self.assertIsInstance(handoff, SelectionHandoff)
                self.assertFalse(handoff.ok)


class HandoffTypesTest(TestCase):
    def test_값을_바꿀_수_없다(self):
        handoff, _ = run()
        request = SelectionRequest("AA", DAY)
        issue = InputIssue(IssueCode.STORE_ERROR, "메시지")

        for value, field in (
            (handoff, "candidates"),
            (request, "company_id"),
            (issue, "code"),
        ):
            with (
                self.subTest(type(value).__name__),
                self.assertRaises(FrozenInstanceError),
            ):
                setattr(value, field, None)

    def test_요청_기본값은_제외_없음_작업_전부다(self):
        request = SelectionRequest("AA", DAY)

        self.assertEqual(request.excluded_driver_ids, frozenset())
        self.assertIsNone(request.target_job_keys)
        self.assertIsNone(InputIssue(IssueCode.STORE_ERROR, "메시지").ref)

    def test_요청이_set을_받으면_frozenset으로_바꿔_해시할_수_있다(self):
        request = SelectionRequest(
            "AA",
            DAY,
            excluded_driver_ids={"D1"},
            target_job_keys={J1.key, J2.key},
        )

        self.assertEqual(request.excluded_driver_ids, frozenset({"D1"}))
        self.assertIsInstance(request.excluded_driver_ids, frozenset)
        self.assertEqual(request.target_job_keys, frozenset({J1.key, J2.key}))
        self.assertIsInstance(request.target_job_keys, frozenset)
        self.assertIsInstance(hash(request), int)
        self.assertEqual(
            request,
            SelectionRequest(
                "AA",
                DAY,
                excluded_driver_ids=frozenset({"D1"}),
                target_job_keys=frozenset({J2.key, J1.key}),
            ),
        )

    def test_set으로_만든_요청도_선별한다(self):
        # D1 제외 + J1만 선별: 자기 배정 없음, D1 제외라 D2 가능, D3 근무 13시부터라 불가 → (D2)
        request = SelectionRequest(
            "AA", DAY, excluded_driver_ids={"D1"}, target_job_keys={J1.key}
        )
        handoff, _ = run(request)

        self.assertTrue(handoff.ok)
        self.assertEqual(candidates_of(handoff), {J1.key: ("D2",)})

    def test_오류_코드는_문자열로_비교된다(self):
        self.assertEqual(
            sorted(IssueCode),
            sorted(
                [
                    "INVALID_REQUEST",
                    "STORE_ERROR",
                    "NAIVE_TIME",
                    "DUPLICATE_JOB",
                    "DUPLICATE_AVAILABILITY",
                    "UNKNOWN_TARGET_JOB",
                    "UNKNOWN_EXCLUDED_DRIVER",
                    "WINDOW_OUT_OF_SHIFT",
                ]
            ),
        )

    def test_ok는_오류가_없을_때만_참이다(self):
        issue = InputIssue(IssueCode.NAIVE_TIME, "메시지")

        self.assertTrue(SelectionHandoff("AA", DAY).ok)
        self.assertFalse(SelectionHandoff("AA", DAY, errors=(issue,)).ok)


@skipUnless(FIXTURES.is_dir(), "tests/fixtures/driver 폴더가 없어 건너뜀")
class JsonStoreScenarioTest(TestCase):
    def run_folder(self, name):
        folder = FIXTURES / name
        given = json.loads((folder / "input.json").read_text(encoding="utf-8"))
        store = JsonStore(folder)
        request = SelectionRequest(
            given["company_id"],
            date.fromisoformat(given["work_date"]),
            frozenset(given["excluded_driver_ids"]),
        )
        return asyncio.run(run_selection(request, store, store, store))

    def test_JsonStore로_기본_시나리오를_손계산_기대값대로_선별한다(self):
        expected = json.loads(
            (FIXTURES / "S01_basic" / "expected.json").read_text(encoding="utf-8")
        )
        handoff = self.run_folder("S01_basic")

        self.assertTrue(handoff.ok)
        actual = {
            f"{c.job_key.reservation_id}:{c.job_key.leg}": list(c.driver_ids)
            for c in handoff.candidates
        }
        self.assertEqual(actual, expected["candidates"])
        self.assertEqual(handoff.available_count, expected["available_count"])
        self.assertEqual(
            [f"{k.reservation_id}:{k.leg}" for k in handoff.unassignable_keys],
            expected["unassignable"],
        )
        # 근무 구간이 넘김 데이터까지 남는다
        self.assertTrue(
            all(a.work_windows for a in handoff.availability if a.available)
        )

    def test_JsonStore가_거부한_시나리오는_STORE_ERROR로_돌려준다(self):
        handoff = self.run_folder("L01_naive_time")

        self.assertFalse(handoff.ok)
        self.assertEqual([e.code for e in handoff.errors], [IssueCode.STORE_ERROR])
        self.assertEqual(handoff.candidates, ())

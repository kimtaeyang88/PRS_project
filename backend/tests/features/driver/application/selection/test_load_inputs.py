import asyncio
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timedelta, timezone
from unittest import TestCase

from features.driver.application.selection.load_inputs import (
    SelectionInputs,
    load_selection_inputs,
)
from features.driver.domain.assignment import Assignment
from features.driver.domain.driver import (
    ConfirmedAssignment,
    Driver,
    DriverAvailability,
)
from features.driver.domain.enums import AssignmentStatus, Leg, Terminal
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.rules import PlanningRules
from features.driver.domain.selection.availability import Agent2Availability, WorkWindow
from features.driver.domain.service.selection import select_candidates

KST = timezone(timedelta(hours=9))
DAY = date(2027, 1, 5)
PREV_DAY = date(2027, 1, 4)
NEXT_DAY = date(2027, 1, 6)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 5, hour, minute, tzinfo=KST)


class FakeDrivers:
    def __init__(self, drivers, availability):
        self._drivers = drivers
        self._availability = availability
        self.calls = []

    async def list_drivers(self, company_id):
        return list(self._drivers)

    async def add_drivers(self, company_id, drivers):
        raise NotImplementedError

    async def list_availability(self, company_id, work_date):
        self.calls.append((company_id, work_date))
        return list(self._availability)

    async def save_availability(self, company_id, work_date, availability):
        raise NotImplementedError


class FakeAssignments:
    """날짜별 배정 저장소 (목록을 주면 근무일(DAY)의 배정, 사전을 주면 날짜별 배정)"""

    def __init__(self, assignments):
        self._by_date = (
            assignments if isinstance(assignments, dict) else {DAY: assignments}
        )
        self.calls = []

    async def list_by_date(self, company_id, work_date):
        self.calls.append((company_id, work_date))
        return list(self._by_date.get(work_date, []))

    async def save_all(self, company_id, work_date, assignments):
        raise NotImplementedError


class FakeJobs:
    def __init__(self, jobs):
        self._jobs = jobs
        self.calls = []

    async def list_jobs(self, company_id, work_date):
        self.calls.append((company_id, work_date))
        return list(self._jobs)


def assignment(assignment_id, driver_id, status):
    interval = BusyInterval(
        JobKey(f"OLD-{assignment_id}", Leg.RELEASE), at(9, 30), at(10, 30)
    )
    return Assignment(
        assignment_id,
        ConfirmedAssignment(driver_id, Terminal.T1, interval),
        "M1",
        status,
    )


WINDOW = WorkWindow(at(5), at(19))
JOB = DriverJob("R1", Leg.INTAKE, Terminal.T1, at(10))


def load(drivers, assignments, jobs, excluded=()):
    return asyncio.run(
        load_selection_inputs(drivers, assignments, jobs, "CO1", DAY, excluded)
    )


class LoadSelectionInputsTest(TestCase):
    def setUp(self):
        self.availability = [
            Agent2Availability("D1", True, work_windows=(WINDOW,)),
            Agent2Availability("D2", True, work_windows=(WINDOW,)),
        ]
        self.drivers = FakeDrivers([Driver("D1", "기사1")], self.availability)
        self.jobs = FakeJobs([JOB])

    def test_세_저장소의_입력을_묶는다(self):
        saved = [assignment("A1", "D1", AssignmentStatus.PENDING)]
        inputs = load(self.drivers, FakeAssignments(saved), self.jobs, ["D9"])

        self.assertEqual(inputs.jobs, (JOB,))
        self.assertEqual(inputs.availability, tuple(self.availability))
        self.assertEqual(inputs.confirmed, (saved[0].detail,))
        self.assertEqual(inputs.excluded_driver_ids, frozenset({"D9"}))

    def test_가맹점과_날짜를_저장소_세_곳에_넘긴다(self):
        assignments = FakeAssignments([])
        load(self.drivers, assignments, self.jobs)
        expected = [("CO1", DAY)]
        self.assertEqual(self.drivers.calls, expected)
        self.assertEqual(self.jobs.calls, expected)
        # 배정은 자정을 넘는 일정 때문에 전날·당일·다음날을 읽는다
        self.assertEqual(
            assignments.calls,
            [("CO1", PREV_DAY), ("CO1", DAY), ("CO1", NEXT_DAY)],
        )

    def test_해제된_배정은_확정_일정에서_뺀다(self):
        saved = [
            assignment("A1", "D1", AssignmentStatus.RELEASED),
            assignment("A2", "D2", AssignmentStatus.PENDING),
            assignment("A3", "D3", AssignmentStatus.COMPLETED),
        ]
        inputs = load(self.drivers, FakeAssignments(saved), self.jobs)
        self.assertEqual([c.driver_id for c in inputs.confirmed], ["D2", "D3"])

    def test_근무표_행이_없는_기사는_입력에_없다(self):
        # 기사 명단에는 D1·D3가 있지만 근무표 행이 있는 기사는 D1뿐
        drivers = FakeDrivers(
            [Driver("D1", "기사1"), Driver("D3", "기사3")],
            [Agent2Availability("D1", True, work_windows=(WINDOW,))],
        )
        inputs = load(drivers, FakeAssignments([]), self.jobs)

        self.assertEqual([a.driver_id for a in inputs.availability], ["D1"])
        result = select_candidates(
            inputs.jobs, inputs.availability, PlanningRules(), inputs.confirmed
        )
        self.assertEqual(result.candidates[0].driver_ids, ("D1",))
        self.assertEqual(result.available_count, 1)

    def test_전날과_다음날_배정도_확정_일정에_넣는다(self):
        saved = {
            PREV_DAY: [assignment("A0", "D1", AssignmentStatus.PENDING)],
            DAY: [assignment("A1", "D2", AssignmentStatus.COMPLETED)],
            NEXT_DAY: [assignment("A2", "D3", AssignmentStatus.PENDING)],
        }
        inputs = load(self.drivers, FakeAssignments(saved), self.jobs)
        self.assertEqual([c.driver_id for c in inputs.confirmed], ["D1", "D2", "D3"])

    def test_전날과_다음날의_해제된_배정은_뺀다(self):
        saved = {
            PREV_DAY: [assignment("A0", "D1", AssignmentStatus.RELEASED)],
            DAY: [assignment("A1", "D2", AssignmentStatus.PENDING)],
            NEXT_DAY: [assignment("A2", "D3", AssignmentStatus.RELEASED)],
        }
        inputs = load(self.drivers, FakeAssignments(saved), self.jobs)
        self.assertEqual([c.driver_id for c in inputs.confirmed], ["D2"])

    def test_여러_날짜에_같은_배정이_있으면_한_번만_넣는다(self):
        same = assignment("A1", "D1", AssignmentStatus.PENDING)
        saved = {
            PREV_DAY: [same],
            DAY: [same, assignment("A2", "D2", AssignmentStatus.PENDING)],
            NEXT_DAY: [same],
        }
        inputs = load(self.drivers, FakeAssignments(saved), self.jobs)
        self.assertEqual([c.driver_id for c in inputs.confirmed], ["D1", "D2"])

    def test_전날_근무일의_자정을_넘는_배정은_당일_새벽_작업을_막는다(self):
        # 전날(01-04) 근무일 배정 D1 23:40~00:30(T1), 당일 00:20 입고 T1 → 출발 23:55
        night = BusyInterval(
            JobKey("OLD", Leg.RELEASE),
            datetime(2027, 1, 4, 23, 40, tzinfo=KST),
            at(0, 30),
        )
        carried = Assignment(
            "A0",
            ConfirmedAssignment("D1", Terminal.T1, night),
            "M1",
            AssignmentStatus.PENDING,
        )
        job = DriverJob("R1", Leg.INTAKE, Terminal.T1, at(0, 20))
        # 출발 23:55가 근무 구간 안이어야 확정 일정 때문에 막히는 것만 확인할 수 있어 밤을 넘는 구간을 쓴다
        overnight = WorkWindow(datetime(2027, 1, 4, 22, 0, tzinfo=KST), at(2))
        drivers = FakeDrivers(
            [],
            [
                Agent2Availability("D1", True, work_windows=(overnight,)),
                Agent2Availability("D2", True, work_windows=(overnight,)),
            ],
        )
        inputs = load(drivers, FakeAssignments({PREV_DAY: [carried]}), FakeJobs([job]))
        result = select_candidates(
            inputs.jobs, inputs.availability, PlanningRules(), inputs.confirmed
        )
        self.assertEqual(result.candidates[0].driver_ids, ("D2",))

    def test_근무_구간이_없는_출근_기사는_결근으로_바꾼다(self):
        rows = [
            Agent2Availability("D1", True),
            Agent2Availability("D2", True, work_windows=(WINDOW,)),
        ]
        inputs = load(FakeDrivers([], rows), FakeAssignments([]), self.jobs)

        self.assertEqual(
            inputs.availability,
            (
                Agent2Availability("D1", False),
                Agent2Availability("D2", True, work_windows=(WINDOW,)),
            ),
        )
        result = select_candidates(
            inputs.jobs, inputs.availability, PlanningRules(), inputs.confirmed
        )
        self.assertEqual(result.candidates[0].driver_ids, ("D2",))
        self.assertEqual(result.available_count, 1)

    def test_근무_구간이_없어도_원래_결근이면_그대로다(self):
        rows = [Agent2Availability("D1", False)]
        inputs = load(FakeDrivers([], rows), FakeAssignments([]), self.jobs)
        self.assertEqual(inputs.availability, tuple(rows))

    def test_근무_구간_개념이_없는_근무표는_그대로_넘긴다(self):
        rows = [DriverAvailability("D1", True)]
        inputs = load(FakeDrivers([], rows), FakeAssignments([]), self.jobs)
        self.assertEqual(inputs.availability, tuple(rows))
        self.assertTrue(inputs.availability[0].available)

    def test_선별에_그대로_넘길_수_있다(self):
        saved = [
            assignment("A1", "D1", AssignmentStatus.RELEASED),
            assignment("A2", "D2", AssignmentStatus.PENDING),
        ]
        inputs = load(self.drivers, FakeAssignments(saved), self.jobs, ["D9"])
        result = select_candidates(
            inputs.jobs,
            inputs.availability,
            PlanningRules(),
            inputs.confirmed,
            inputs.excluded_driver_ids,
        )
        # D1은 해제된 배정이라 가능, D2는 대기 배정(09:30~10:30)과 겹쳐 불가
        self.assertEqual(result.candidates[0].driver_ids, ("D1",))

    def test_제외_기사_기본값은_비어_있다(self):
        inputs = asyncio.run(
            load_selection_inputs(
                self.drivers, FakeAssignments([]), self.jobs, "CO1", DAY
            )
        )
        self.assertEqual(inputs.excluded_driver_ids, frozenset())

    def test_값을_바꿀_수_없다(self):
        inputs = load(self.drivers, FakeAssignments([]), self.jobs)
        self.assertIsInstance(inputs, SelectionInputs)
        with self.assertRaises(FrozenInstanceError):
            inputs.jobs = ()  # type: ignore[misc]

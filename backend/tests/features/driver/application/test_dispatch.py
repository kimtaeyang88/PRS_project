"""기사 배정 흐름의 단계 사이 변환 (순수 함수)"""

from datetime import date
from unittest import TestCase

from features.driver.application.dispatch import (
    DispatchProgress,
    DispatchRequest,
    DispatchStage,
    DispatchTrigger,
    to_recommendation_input,
    to_selection_request,
)
from features.driver.application.selection.handoff import SelectionHandoff
from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Leg, Terminal, Traffic
from features.driver.domain.job import DriverJob, JobKey
from features.driver.domain.service.selection import JobCandidates
from tests.features.driver.recommendation_samples import at

DAY = date(2026, 12, 30)
A = JobKey("A", Leg.INTAKE)
B = JobKey("B", Leg.INTAKE)


def request(**kwargs) -> DispatchRequest:
    base = {
        "run_id": "run-1",
        "company_id": "CO1",
        "work_date": DAY,
        "trigger": DispatchTrigger.SAME_DAY,
    }
    return DispatchRequest(**(base | kwargs))


class ToSelectionRequestTest(TestCase):
    def test_식별자를_그대로_옮긴다(self):
        got = to_selection_request(
            request(excluded_driver_ids=frozenset({"D9"}), target_job_keys=None)
        )
        self.assertEqual(got.company_id, "CO1")
        self.assertEqual(got.work_date, DAY)
        self.assertEqual(got.excluded_driver_ids, frozenset({"D9"}))
        self.assertIsNone(got.target_job_keys)

    def test_당일_흐름의_대상_작업이_전달된다(self):
        got = to_selection_request(request(target_job_keys=frozenset({A, B})))
        self.assertEqual(got.target_job_keys, frozenset({A, B}))

    def test_set으로_받아도_frozenset이_된다(self):
        got = request(excluded_driver_ids={"D1"}, target_job_keys={A})
        self.assertEqual(got.excluded_driver_ids, frozenset({"D1"}))
        self.assertEqual(got.target_job_keys, frozenset({A}))
        hash(got)

    def test_전날_흐름에는_대상_작업을_줄_수_없다(self):
        with self.assertRaises(ValueError):
            request(trigger=DispatchTrigger.DAY_AHEAD, target_job_keys=frozenset({A}))

    def test_도로_상황_기본값은_평소다(self):
        self.assertIs(request().traffic, Traffic.NORMAL)


class ToRecommendationInputTest(TestCase):
    def handoff(self) -> SelectionHandoff:
        jobs = (
            DriverJob("A", Leg.INTAKE, Terminal.T1, at(9)),
            DriverJob("B", Leg.INTAKE, Terminal.T1, at(9)),  # 가능 기사 0명
        )
        return SelectionHandoff(
            "CO1",
            DAY,
            candidates=(JobCandidates(A, ("D1", "D2")), JobCandidates(B, ())),
            available_count=2,
            unassignable_keys=(B,),
            availability=(
                DriverAvailability("D1", True),
                DriverAvailability("D2", True),
                DriverAvailability("D3", False),
            ),
            excluded_driver_ids=frozenset({"D3", "D2"}),
            jobs=jobs,
        )

    def test_작업_후보_근무표_제외_기사를_그대로_옮긴다(self):
        handoff = self.handoff()
        got = to_recommendation_input(handoff)
        self.assertEqual(got.jobs, handoff.jobs)
        self.assertEqual(got.candidates, handoff.candidates)
        self.assertEqual(got.drivers, handoff.availability)
        self.assertEqual(got.confirmed, handoff.confirmed)
        # 제외 기사는 정렬한 튜플
        self.assertEqual(got.excluded_driver_ids, ("D2", "D3"))

    def test_가능_기사가_0명인_작업이_작업과_후보에_남는다(self):
        got = to_recommendation_input(self.handoff())
        self.assertIn(B, [j.key for j in got.jobs])
        self.assertEqual({c.job_key: c.driver_ids for c in got.candidates}[B], ())


class DispatchProgressTest(TestCase):
    def test_멈춘_상태만_기다리는_중이다(self):
        self.assertTrue(
            DispatchProgress("r", DispatchStage.CONFIRM_HEADCOUNT).is_waiting
        )
        self.assertFalse(DispatchProgress("r", DispatchStage.DONE).is_waiting)

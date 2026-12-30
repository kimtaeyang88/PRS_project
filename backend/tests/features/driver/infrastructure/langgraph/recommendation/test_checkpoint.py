from dataclasses import fields, is_dataclass
from datetime import date, datetime, timedelta
from unittest import TestCase

from features.driver.application.recommendation.service import RecommendationService
from features.driver.application.selection.handoff import (
    InputIssue,
    IssueCode,
    SelectionHandoff,
    SelectionRequest,
)
from features.driver.domain.driver import (
    ConfirmedAssignment,
    DriverAvailability,
    WorkWindow,
)
from features.driver.domain.enums import (
    AssignReason,
    Handover,
    Leg,
    Shift,
    Terminal,
)
from features.driver.domain.job import BusyInterval, DriverJob, JobKey
from features.driver.domain.recommendation.ai_adjustment import AiStatus
from features.driver.domain.rules import KST, PlanningRules
from features.driver.domain.service.assignment import (
    AssignmentPlan,
    Chain,
    RecommendedAssignment,
)
from features.driver.domain.service.selection import JobCandidates
from features.driver.infrastructure.langgraph.recommendation.checkpoint import (
    create_serializer,
)
from tests.features.driver.recommendation_samples import chain_input

DAY = date(2027, 1, 5)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 5, hour, minute, tzinfo=KST)


RELEASE = DriverJob("R1", Leg.RELEASE, Terminal.T1, at(14))
INTAKE = DriverJob("R2", Leg.INTAKE, Terminal.T2, at(10), Handover.CONTACTLESS)
SAVED = ConfirmedAssignment(
    "D1", Terminal.T1, BusyInterval(JobKey("R9", Leg.INTAKE), at(8), at(8, 50))
)


def round_trip(value):
    serializer = create_serializer()
    # 허용 목록에 없는 타입을 읽으면 langgraph가 경고를 남긴다.
    with TestCase().assertNoLogs("langgraph", "WARNING"):
        return serializer.loads_typed(serializer.dumps_typed(value))


def as_tuples(value):
    """저장하면 tuple이 list로 돌아오므로 list를 tuple로 되돌려 원래 값과 비교한다."""
    if is_dataclass(value) and not isinstance(value, type):
        return type(value)(
            **{f.name: as_tuples(getattr(value, f.name)) for f in fields(value)}
        )
    if isinstance(value, list):
        return tuple(as_tuples(v) for v in value)
    return value


class SelectionStateCheckpointTest(TestCase):
    def test_선별_요청을_같은_타입과_값으로_되돌린다(self):
        request = SelectionRequest(
            "CO1", DAY, frozenset({"D3"}), frozenset({RELEASE.key})
        )
        restored = round_trip(request)
        self.assertIs(type(restored), SelectionRequest)
        self.assertEqual(restored, request)

    def test_작업과_확정_일정을_담은_선별_결과를_같은_타입과_값으로_되돌린다(self):
        handoff = SelectionHandoff(
            "CO1",
            DAY,
            candidates=(
                JobCandidates(RELEASE.key, ("D1", "D2")),
                JobCandidates(INTAKE.key, ()),
            ),
            available_count=2,
            unassignable_keys=(INTAKE.key,),
            availability=(
                DriverAvailability(
                    "D1", True, Shift.ALL_DAY, (WorkWindow(at(5), at(19)),)
                ),
                DriverAvailability("D2", True, Shift.MORNING),
            ),
            excluded_driver_ids=frozenset({"D3"}),
            errors=(InputIssue(IssueCode.STORE_ERROR, "메시지", "R1:RELEASE"),),
            jobs=(RELEASE, INTAKE),
            confirmed=(SAVED,),
        )
        restored = round_trip({"selection_handoff": handoff})["selection_handoff"]

        self.assertIs(type(restored), SelectionHandoff)
        self.assertEqual(as_tuples(restored), handoff)
        # 안에 든 값도 같은 타입으로 돌아온다.
        self.assertIs(type(restored.jobs[0]), DriverJob)
        self.assertIs(type(restored.confirmed[0]), ConfirmedAssignment)
        self.assertIs(type(restored.confirmed[0].interval), BusyInterval)
        self.assertIs(type(restored.candidates[0]), JobCandidates)
        self.assertIs(type(restored.availability[0]), DriverAvailability)
        self.assertIs(type(restored.availability[0].work_windows[0]), WorkWindow)
        self.assertIs(type(restored.availability[1]), DriverAvailability)
        self.assertIs(type(restored.errors[0]), InputIssue)
        self.assertIs(type(restored.errors[0].code), IssueCode)
        self.assertIsInstance(restored.excluded_driver_ids, frozenset)


class AssignmentPlanCheckpointTest(TestCase):
    def test_묶음을_담은_배정표를_같은_타입과_값으로_되돌린다(self):
        chain = Chain(RELEASE.key, INTAKE.key, at(13, 30), at(14), at(14, 20), at(15))
        plan = AssignmentPlan(
            recommendations=(
                RecommendedAssignment(
                    SAVED, timedelta(minutes=10), AssignReason.ONLY_CANDIDATE
                ),
            ),
            unassigned_keys=(JobKey("R7", Leg.INTAKE),),
            chains=(chain,),
        )
        restored = round_trip({"plan": plan})["plan"]

        self.assertIs(type(restored), AssignmentPlan)
        self.assertEqual(as_tuples(restored), plan)
        self.assertIs(type(restored.chains[0]), Chain)
        self.assertIs(type(restored.recommendations[0]), RecommendedAssignment)


class RecommendationStateCheckpointTest(TestCase):
    def test_추천_입력과_배정표가_든_상태를_저장하고_복원할_수_있다(self):
        data = chain_input()
        plan = RecommendationService(PlanningRules()).recommend(data)
        state = {"data": data, "plan": plan, "ai_status": AiStatus.OFF}
        restored = round_trip(state)
        # 저장하면 tuple이 list로 바뀌므로 안의 값만 비교
        after = restored["plan"]
        self.assertEqual(tuple(restored["data"].jobs), data.jobs)
        self.assertEqual(tuple(after.recommendations), plan.recommendations)
        self.assertEqual(tuple(after.chains), plan.chains)

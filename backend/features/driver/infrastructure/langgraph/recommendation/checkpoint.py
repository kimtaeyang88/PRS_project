"""
<멈춘 흐름 보관 형식 정의>

관리자의 답을 기다리는 동안 상태를 저장하고 다시 읽을 때 허용할 값의 종류
상태에 새로운 종류의 값을 넣으면 여기에도 추가

1. create_serializer
    - checkpointer에 넣을 변환기 생성
"""

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from ....application.dispatch import DispatchRequest, DispatchTrigger
from ....application.recommendation.results import RecommendationInput
from ....application.selection.handoff import (
    InputIssue,
    IssueCode,
    SelectionHandoff,
    SelectionRequest,
)
from ....domain.driver import ConfirmedAssignment, DriverAvailability
from ....domain.enums import (
    AssignReason,
    Handover,
    Leg,
    Shift,
    Terminal,
    Traffic,
    Transport,
)
from ....domain.job import BusyInterval, DriverJob, JobKey
from ....domain.recommendation.ai_adjustment import AiStatus
from ....domain.rules import FieldRules
from ....domain.selection.availability import Agent2Availability, WorkWindow
from ....domain.service.assignment import (
    AssignmentPlan,
    Chain,
    RecommendedAssignment,
)
from ....domain.service.selection import JobCandidates

# 상태에 실리는 타입 (중첩된 타입, 상태 안의 dict 키로 쓰이는 enum 포함)
_ALLOWED = (
    Agent2Availability,
    AiStatus,
    AssignmentPlan,
    AssignReason,
    BusyInterval,
    Chain,
    ConfirmedAssignment,
    DispatchRequest,
    DispatchTrigger,
    DriverAvailability,
    DriverJob,
    FieldRules,
    Handover,
    InputIssue,
    IssueCode,
    JobCandidates,
    JobKey,
    Leg,
    RecommendationInput,
    RecommendedAssignment,
    SelectionHandoff,
    SelectionRequest,
    Shift,
    Terminal,
    Traffic,
    Transport,
    WorkWindow,
)


def create_serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=_ALLOWED)

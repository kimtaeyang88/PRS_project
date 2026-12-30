"""
<멈춘 흐름 보관 형식 정의>

관리자의 답을 기다리는 동안 상태를 저장하고 다시 읽을 때 허용할 값의 종류
상태에 새로운 종류의 값을 넣으면 여기에도 추가

1. create_serializer
    - checkpointer에 넣을 변환기 생성
"""

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from ....application.recommendation.results import RecommendationInput
from ....domain.driver import ConfirmedAssignment, DriverAvailability
from ....domain.enums import AssignReason, Handover, Leg, Shift, Terminal
from ....domain.job import BusyInterval, DriverJob, JobKey
from ....domain.recommendation.ai_adjustment import AiStatus
from ....domain.recommendation.chain_assignment import ChainedPlan
from ....domain.recommendation.chaining import Chain
from ....domain.selection.selection import JobCandidates
from ....domain.service.assignment import RecommendedAssignment

_ALLOWED = (
    AiStatus,
    AssignReason,
    BusyInterval,
    Chain,
    ChainedPlan,
    ConfirmedAssignment,
    DriverAvailability,
    DriverJob,
    Handover,
    JobCandidates,
    JobKey,
    Leg,
    RecommendationInput,
    RecommendedAssignment,
    Shift,
    Terminal,
)


def create_serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=_ALLOWED)

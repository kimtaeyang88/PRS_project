"""
<기사 배정 흐름의 인원 예측 노드>

작업 저장소에서 그날 작업을 읽어 필요한 인원을 예측하고, 관리자가 인원을 확정할 때까지 멈춤

1. HeadcountNodes
    - forecast_headcount : 그날 작업으로 필요 인원 예측
    - confirm_headcount : 예측 요약을 보여 주고 관리자가 확정한 인원을 받음 (HITL)
2. parse_headcount
    - 재개 값(확정 인원) 확인
3. 내부 헬퍼
    - _summary : 관리자에게 보여 줄 예측 요약
"""

from langgraph.types import interrupt

from features.driver.application.headcount.integration import forecast_day_ahead
from features.driver.domain.enums import Traffic
from features.driver.domain.headcount.headcount import Forecast
from features.driver.domain.headcount.models import Timetable, TravelRules
from features.driver.domain.ports import DriverJobRepository
from features.driver.infrastructure.langgraph.nodes.common import planning_rules
from features.driver.infrastructure.langgraph.state import DispatchState


def parse_headcount(answer: object) -> int:
    """
    확정 인원 확인 (0 이상의 정수, bool은 정수로 보지 않음)
    """
    if isinstance(answer, bool) or not isinstance(answer, int) or answer < 0:
        raise ValueError("확정 인원은 0 이상의 정수여야 합니다.")
    return answer


def _summary(forecast: Forecast) -> dict:
    """
    관리자에게 보여 줄 예측 요약 (전체 결과는 상태의 forecast에 있음)
    """
    return {
        "need_min": forecast["need_min"],
        "need_max": forecast["need_max"],
        "complete": forecast["complete"],
        "normal_complete": forecast["normal_complete"],
        "busy_complete": forecast["busy_complete"],
    }


class HeadcountNodes:
    """
    인원 예측 단계의 노드 묶음
    """

    def __init__(
        self,
        jobs: DriverJobRepository,
        travel_rules: TravelRules,  # 인원 예측의 평소 이동 기준 (wiring에서 받음)
        timetable: Timetable,  # 터미널 간 셔틀 출발표 (wiring에서 받음)
    ) -> None:
        self._jobs = jobs
        self._travel_rules = travel_rules
        self._timetable = timetable

    async def forecast_headcount(self, state: DispatchState) -> dict:
        """
        그날 작업으로 필요 인원 예측

        - 그날 기준값(rules)도 여기서 만듦 (선별과 추천이 같은 값을 씀)
        - 도로 상황이 막힘이면 예측도 막힐 때의 이동 기준(busy)으로 계산
          (TravelRules(congested=True)는 회사 차 시간만 바뀌어서 쓰지 않음)
        """
        request = state["request"]
        travel = self._travel_rules
        if request.traffic is Traffic.CONGESTED:
            travel = travel.busy()
        jobs = await self._jobs.list_jobs(request.company_id, request.work_date)
        forecast = forecast_day_ahead(
            jobs,
            work_date=request.work_date,
            rules=travel,
            timetable=self._timetable,
        )
        return {"rules": planning_rules(request), "forecast": forecast}

    async def confirm_headcount(self, state: DispatchState) -> dict:
        """
        예측 요약을 보여 주고 관리자가 확정한 인원(int)을 받을 때까지 멈춤
        """
        answer = interrupt(_summary(state["forecast"]))
        return {"confirmed_headcount": parse_headcount(answer)}

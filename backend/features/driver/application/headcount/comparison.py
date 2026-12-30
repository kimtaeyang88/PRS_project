"""평소와 혼잡 조건에서 경로 수와 명단으로 가능한 작업을 따로 계산한다."""

from dataclasses import replace
from typing import Literal, TypedDict

from ...domain.headcount.headcount import Forecast, forecast_headcount
from ...domain.headcount.models import Timetable
from ...domain.headcount.roster import check_roster
from ...domain.headcount.timetable import timetable as default_timetable
from .integration import Scenario


def in_traffic(case: Scenario) -> Scenario:
    """기사별 개인 간격은 유지하고 이동 기준과 회사차 운행만 혼잡 조건으로 바꾼다."""
    people = (
        None
        if case.drivers is None
        else tuple(
            replace(driver, rules=driver.rules.busy()) for driver in case.drivers
        )
    )
    return replace(
        case,
        rules=case.rules.busy(),
        drivers=people,
        vehicles=case.busy_vehicles if case.vehicles else (),
    )


class DayReport(TypedDict):
    """관리자 검토용 결과. ②의 기사 후보나 ③의 배정을 확정하지 않는다."""

    forecast: Forecast
    roster: dict[str, dict]
    alerts: list[str]
    cancelled: int
    status: Literal["REVIEW_REQUIRED"]
    work_date: str


def analyse(case: Scenario, timetable: Timetable | None = None) -> DayReport:
    """경로 수요와 실제 근무표의 도착 가능성을 분리해 계산한다."""
    timetable = timetable or default_timetable()
    forecast = forecast_headcount(case.jobs, case.rules, timetable)
    busy = in_traffic(case)
    roster = {
        k: check_roster(v.jobs, v.rules, timetable, v.drivers, v.vehicles)
        for k, v in (("basic", case), ("buffered", busy))
    }
    alerts = list(case.busy_warnings) if case.vehicles else []
    if not forecast["complete"]:
        alerts.append(
            "처리할 수 없는 예약이 있는 조건은 총인원을 보류합니다. 미해결 사유를 확인하세요."
        )
    if case.drivers is None:
        alerts.append("근무표 미입력 · 출근 가능 인원과 부족 여부를 알 수 없습니다.")
    for k, caption in (("basic", "평소"), ("buffered", "혼잡")):
        plan = roster[k]
        if plan["unassigned"]:
            alerts.append(
                f"{caption} 조건에서 {len(plan['unassigned'])}건의 담당 경로를 찾지 못했습니다."
            )
    if (
        forecast["by_shift"]["BRIDGE"]["keys"]
        or forecast["by_shift"]["BRIDGE"]["buffered_keys"]
    ):
        alerts.append("근무조 경계를 벗어나거나 넘는 업무가 있습니다.")
    if forecast["complete"] and forecast["need_min"] != forecast["need_max"]:
        alerts.append("평소와 혼잡 시 필요한 경로 수가 다릅니다.")
    if case.notices or case.memos:
        alerts.append(
            "현장 메모와 공지를 직접 확인하세요. 원계산에는 반영하지 않았습니다."
        )
    if case.questions:
        alerts.append("가정 질문은 원계획을 변경하지 않습니다.")
    return {
        "forecast": forecast,
        "roster": roster,
        "alerts": alerts,
        "cancelled": case.cancelled,
        "status": "REVIEW_REQUIRED",
        "work_date": case.day,
    }

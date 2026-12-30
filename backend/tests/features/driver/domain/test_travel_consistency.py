"""
인원 예측(TravelRules)과 배치 추천(PlanningRules)의 이동 시간이 같은지 확인한다.

두 모델은 같은 현장 답변을 각자 가진다. 한쪽만 바뀌면 인원 예측과 배치 추천이
서로 다른 이동 시간으로 계산하므로, 같은 뜻의 값 쌍을 모두 비교한다.

- 인원 예측: TravelRules 필드 (분)
- 배치 추천: PlanningRules.travel/duration(분으로 환산)과 이동 표 상수

혼잡 값은 TravelRules().busy()가 만든다. TravelRules(congested=True)만으로는
회사 차 시간(company_minutes)만 바뀌고 나머지 필드는 평소 값 그대로다.
"""

from unittest import TestCase

from features.driver.domain.enums import Leg, Terminal, Traffic, Transport
from features.driver.domain.headcount.models import TravelRules
from features.driver.domain.rules import _RELEASE_PREPARE, PlanningRules


def minutes(delta):
    return delta.total_seconds() / 60


def pairs(traffic):
    """(이름, 인원 예측 값, 배치 추천 값) 목록. traffic은 Traffic 값."""
    busy = traffic is Traffic.CONGESTED
    base = TravelRules()
    rules = base.busy() if busy else base
    flagged = TravelRules(congested=busy)
    shuttle = PlanningRules(transport=Transport.SHUTTLE, traffic=traffic)
    company = PlanningRules(transport=Transport.COMPANY_CAR, traffic=traffic)

    def intake_return(field_rules, terminal):
        # 입고 복귀 = 전체 소요 - 가는 시간 (고객 차로 차고지에 돌아오는 시간)
        return minutes(
            field_rules.duration(Leg.INTAKE, terminal)
            - field_rules.travel(Leg.INTAKE, terminal)
        )

    def release_go(field_rules, terminal):
        # 출고 가는 시간에서 출발 전 준비 시간을 뺀 값 (고객 차로 터미널에 가는 시간)
        return minutes(field_rules.travel(Leg.RELEASE, terminal)) - _RELEASE_PREPARE

    def release_back(field_rules, terminal):
        # 출고 복귀 = 전체 소요 - 가는 시간 (셔틀이나 회사 차로 차고지에 돌아오는 시간)
        return minutes(
            field_rules.duration(Leg.RELEASE, terminal)
            - field_rules.travel(Leg.RELEASE, terminal)
        )

    t1, t2 = Terminal.T1, Terminal.T2
    return [
        ("입고 T1 (intake_t1)", rules.intake_t1, intake_return(shuttle, t1)),
        ("입고 T2 (intake_t2)", rules.intake_t2, intake_return(shuttle, t2)),
        ("출고 T1 (release_t1)", rules.release_t1, release_go(shuttle, t1)),
        ("출고 T2 (release_t2)", rules.release_t2, release_go(shuttle, t2)),
        ("출고 준비 (preparation)", rules.preparation, _RELEASE_PREPARE),
        # 차고지 셔틀: 입고는 가는 길, 출고는 복귀 길에 탄다
        (
            "차고지 셔틀 T1 입고 (yard_shuttle)",
            rules.yard_minutes("T1"),
            minutes(shuttle.travel(Leg.INTAKE, t1)),
        ),
        (
            "차고지 셔틀 T2 입고 (yard_shuttle_t2)",
            rules.yard_minutes("T2"),
            minutes(shuttle.travel(Leg.INTAKE, t2)),
        ),
        (
            "차고지 셔틀 T1 출고 (yard_shuttle)",
            rules.yard_minutes("T1"),
            release_back(shuttle, t1),
        ),
        (
            "차고지 셔틀 T2 출고 (yard_shuttle_t2)",
            rules.yard_minutes("T2"),
            release_back(shuttle, t2),
        ),
        # 회사 차: 혼잡 여부는 TravelRules(congested=...)가 직접 정한다
        (
            "회사 차 T1 입고 (company_minutes)",
            flagged.company_minutes("T1"),
            minutes(company.travel(Leg.INTAKE, t1)),
        ),
        (
            "회사 차 T2 입고 (company_minutes)",
            flagged.company_minutes("T2"),
            minutes(company.travel(Leg.INTAKE, t2)),
        ),
        (
            "회사 차 T1 출고 (company_minutes)",
            flagged.company_minutes("T1"),
            release_back(company, t1),
        ),
        (
            "회사 차 T2 출고 (company_minutes)",
            flagged.company_minutes("T2"),
            release_back(company, t2),
        ),
    ]


class TravelConsistencyTest(TestCase):
    def check(self, traffic):
        for name, headcount, recommendation in pairs(traffic):
            with self.subTest(traffic=traffic.value, pair=name):
                self.assertEqual(
                    headcount,
                    recommendation,
                    f"{name} ({traffic.value}): 인원 예측 {headcount}분, "
                    f"배치 추천 {recommendation}분",
                )

    def test_normal_travel_minutes_match(self):
        self.check(Traffic.NORMAL)

    def test_congested_travel_minutes_match(self):
        self.check(Traffic.CONGESTED)

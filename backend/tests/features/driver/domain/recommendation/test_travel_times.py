from datetime import datetime, timedelta, timezone
from unittest import TestCase

from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Leg, Terminal
from features.driver.domain.job import DriverJob
from features.driver.domain.recommendation.travel_times import (
    FieldRules,
    Traffic,
    Transport,
)
from features.driver.domain.selection.selection import select_candidates
from features.driver.domain.service.assignment import recommend_assignments

KST = timezone(timedelta(hours=9))
SHUTTLE, CAR = Transport.SHUTTLE, Transport.COMPANY_CAR
NORMAL, CONGESTED = Traffic.NORMAL, Traffic.CONGESTED


def recommend(jobs, rules):
    drivers = [DriverAvailability("D1", True)]
    selected = select_candidates(jobs, drivers, rules)
    return recommend_assignments(jobs, selected.candidates, drivers, rules)


class FieldRulesTest(TestCase):
    def test_going_and_total_minutes(self):
        cases = [
            # 업무, 터미널, 이동 수단, 도로 상황, 가는 시간, 전체 시간
            (Leg.INTAKE, Terminal.T1, SHUTTLE, NORMAL, 30, 50),
            (Leg.INTAKE, Terminal.T1, SHUTTLE, CONGESTED, 40, 65),
            (Leg.INTAKE, Terminal.T2, SHUTTLE, NORMAL, 35, 60),
            (Leg.INTAKE, Terminal.T2, SHUTTLE, CONGESTED, 45, 75),
            (Leg.INTAKE, Terminal.T1, CAR, NORMAL, 12, 32),
            (Leg.INTAKE, Terminal.T2, CAR, CONGESTED, 20, 50),
            (Leg.RELEASE, Terminal.T1, SHUTTLE, NORMAL, 17, 47),
            (Leg.RELEASE, Terminal.T1, SHUTTLE, CONGESTED, 20, 60),
            (Leg.RELEASE, Terminal.T2, SHUTTLE, NORMAL, 20, 55),
            (Leg.RELEASE, Terminal.T2, SHUTTLE, CONGESTED, 25, 70),
            (Leg.RELEASE, Terminal.T1, CAR, NORMAL, 17, 29),
            (Leg.RELEASE, Terminal.T2, CAR, CONGESTED, 25, 45),
        ]
        for leg, terminal, transport, traffic, go, total in cases:
            with self.subTest(
                leg=leg, terminal=terminal, transport=transport, traffic=traffic
            ):
                rules = FieldRules(transport=transport, traffic=traffic)
                self.assertEqual(rules.travel(leg, terminal), timedelta(minutes=go))
                self.assertEqual(
                    rules.duration(leg, terminal), timedelta(minutes=total)
                )

    def test_recommendation_uses_field_times(self):
        scheduled_at = datetime(2026, 12, 30, 9, tzinfo=KST)
        job = DriverJob("A", Leg.INTAKE, Terminal.T1, scheduled_at)
        interval = recommend([job], FieldRules()).recommendations[0].assignment.interval
        self.assertEqual(interval.start, scheduled_at - timedelta(minutes=30))
        self.assertEqual(interval.end, scheduled_at + timedelta(minutes=20))

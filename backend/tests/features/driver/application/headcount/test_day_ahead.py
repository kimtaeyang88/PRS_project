from dataclasses import replace
from datetime import UTC
from unittest import TestCase

from features.driver.application.headcount.validation import read_rules
from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Handover, Leg, Shift
from features.driver.domain.headcount.models import TravelRules
from features.driver.domain.rules import PlanningRules
from features.driver.domain.service.assignment import recommend_assignments
from features.driver.domain.service.headcount import forecast_headcount
from features.driver.domain.service.selection import select_candidates

from .dummy_loader import appointment, demand, report


class DayAheadTest(TestCase):
    def setUp(self):
        self.jobs = (appointment("R01", 9), appointment("R02", 9, 50))
        self.people = (DriverAvailability("D01", True, Shift.MORNING),)

    def test_기존_동시점유와_전날_경로의_차이를_확인한다(self):
        old = forecast_headcount(self.jobs, PlanningRules())
        self.assertEqual((old.need_min, old.need_max), (1, 2))
        self.assertEqual(demand(self.jobs)["need_min"], 2)
        self.assertEqual(demand(self.jobs, min_gap_minutes=0)["need_min"], 1)

    def test_인도_후_10분_여유를_예측과_명단에_같이_적용한다(self):
        release = appointment("O", 9, leg=Leg.RELEASE)
        for minute, count in ((5, 2), (9, 2), (10, 1)):
            with self.subTest(minute=minute):
                jobs = [release, appointment("I", 9, minute)]
                result = report(jobs, self.people)
                forecast = result["forecast"]
                self.assertEqual(forecast["rules"]["min_gap_minutes"], 10)
                self.assertEqual(forecast["need_min"], count)
                self.assertEqual(forecast["need_max"], count)
                for plan in result["roster"].values():
                    self.assertEqual(plan["complete"], count == 1)
        jobs = [release, appointment("I", 9, 5)]
        comparison = report(jobs, self.people, overrides={"min_gap_minutes": 0})
        self.assertEqual(comparison["forecast"]["need_min"], 1)
        self.assertTrue(comparison["roster"]["basic"]["complete"])

    def test_같은_예약으로_가능_기사_선별과_배정까지_계산한다(self):
        jobs = self.jobs[:1]
        rules = PlanningRules()
        self.assertTrue(report(jobs, self.people)["roster"]["basic"]["complete"])
        cand = select_candidates(jobs, self.people, rules)
        plan = recommend_assignments(jobs, cand.candidates, self.people, rules)
        self.assertEqual(len(plan.recommendations), 1)
        self.assertEqual(plan.unassigned_keys, ())

    def test_시차를_변환하고_시간대가_없으면_거부한다(self):
        j = self.jobs[0]
        utc = replace(j, scheduled_at=j.scheduled_at.astimezone(UTC))
        self.assertEqual(demand([j]), demand([utc]))
        with self.assertRaises(ValueError):
            demand([replace(j, scheduled_at=j.scheduled_at.replace(tzinfo=None))])

    def test_같은_예약의_입출고는_구분하고_같은_업무는_거부한다(self):
        same = replace(self.jobs[0], leg=Leg.RELEASE)
        self.assertEqual(demand([same, self.jobs[0]])["workload_summary"]["total"], 2)
        with self.assertRaises(ValueError):
            demand([same, same])

    def test_비대면_입고는_혼잡_조건마다_다시_배치한다(self):
        fixed = [appointment(f"J{i}", 9) for i in range(3)]
        flex = [
            replace(appointment(f"C{i}", 9), handover=Handover.CONTACTLESS)
            for i in range(3)
        ]
        result = demand([*fixed, *flex])
        self.assertEqual([result["need_min"], result["need_max"]], [3, 3])
        late = demand(
            [replace(appointment("C", 18, 55), handover=Handover.CONTACTLESS)]
        )
        self.assertFalse(late["complete"])

    def test_비대면_회수_마감을_넘기면_처리_가능한_건수만_제시한다(self):
        j = replace(appointment("C", 18, 40), handover=Handover.CONTACTLESS)
        f = demand([j])
        self.assertTrue(f["normal_complete"])
        self.assertFalse(f["busy_complete"])
        self.assertFalse(f["complete"])
        self.assertEqual(len(f["buffered"]["unresolved"]), 1)
        self.assertEqual(f["basic"]["paths"][0][0]["finish"], "19:00")

    def test_평소_3분의_틈과_혼잡_5분의_겹침을_구분한다(self):
        jobs = [appointment("I", 9), appointment("O", 9, 40, Leg.RELEASE)]
        # 여유를 0분으로 설정해 차량 이동 시간의 차이만 비교한다.
        result = report(jobs, self.people, overrides={"min_gap_minutes": 0})
        f = result["forecast"]
        self.assertEqual([f["need_min"], f["need_max"]], [1, 2])
        self.assertEqual(
            [p["start"] for p in f["basic"]["paths"][0]], ["09:00", "09:23"]
        )
        self.assertEqual(len(result["roster"]["buffered"]["unassigned"]), 1)
        self.assertEqual(demand(jobs, lot_full=True, min_gap_minutes=0)["need_min"], 2)
        self.assertEqual(demand(jobs, min_gap_minutes=3)["need_min"], 1)
        self.assertEqual(demand(jobs, min_gap_minutes=4)["need_min"], 2)
        self.assertEqual(
            demand(jobs, min_gap_minutes=0, min_start_gap_minutes=24)["need_min"], 2
        )

    def test_처리_불가능한_조건에는_총인원을_제시하지_않는다(self):
        for job, reason in (
            (replace(appointment("I", 18, 40), handover=Handover.CONTACTLESS), "마감"),
            (appointment("O", 0, 18, Leg.RELEASE), "전날"),
        ):
            with self.subTest(job=job):
                result = demand([job])
                self.assertEqual(result["need_min"], 1)
                self.assertIsNone(result["need_max"])
                self.assertFalse(result["complete"])
                self.assertEqual(result["buffered"]["count"], 0)
                self.assertIn(reason, result["buffered"]["unresolved"][0]["reason"])
                mixed = demand([job, appointment("K", 9)])
                self.assertIsNone(mixed["need_max"])
                self.assertEqual(mixed["buffered"]["count"], 1)
        self.assertEqual(demand([])["need_max"], 0)

    def test_근무조의_기본값과_운영일_설정은_같은_검증을_거친다(self):
        self.assertEqual(read_rules({}), TravelRules())
        exported = read_rules({"am_start": "04:00", "pm_end": "24:00"})
        self.assertEqual(exported, TravelRules(am_start=240, pm_end=1440))
        job = appointment("E", 4, 30)
        self.assertEqual(demand([job])["by_shift"]["BRIDGE"]["jobs"], 1)
        config = {"am_start": "04:00"}
        result = report([job], self.people, overrides=config)
        self.assertEqual(result["forecast"]["by_shift"]["AM"]["jobs"], 1)
        self.assertTrue(result["roster"]["basic"]["complete"])
        with self.assertRaises(ValueError):
            read_rules(config, TravelRules(), personal=True)
        # 근무조 경계는 오전 05~12시, 오후 12~19시다(오전 끝과 오후 시작이 같음).
        self.assertRaises(ValueError, TravelRules, am_start=720)
        self.assertRaises(ValueError, TravelRules, am_end=721)
        self.assertRaises(ValueError, TravelRules, pm_end=720)
        self.assertRaises(ValueError, TravelRules, pm_end=1441)
        self.assertRaises(ValueError, TravelRules, contactless_intake_deadline=1441)

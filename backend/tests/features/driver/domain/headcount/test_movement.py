from dataclasses import replace
from itertools import pairwise
from unittest import TestCase

from features.driver.domain.headcount.entities import (
    Leg,
    Terminal,
)
from features.driver.domain.headcount.models import (
    CompanyTrip,
    RouteJob,
    TravelRules,
)
from features.driver.domain.headcount.movement import make_route, reposition
from features.driver.domain.headcount.timetable import timetable
from tests.features.driver.application.headcount.dummy_loader import appointment, demand


class MovementTest(TestCase):
    def test_셔틀을_1분_차이로_놓치면_한_명이_더_필요하다(self):
        j = [
            appointment("X", 5, 55, Leg.RELEASE),
            appointment("Y", 6, 35, term=Terminal.T2),
        ]
        # 05:55 인도 + 연속 업무 여유 10분 + 승차 전 이동 3분 = 06:08 탑승
        result = demand(j, before_board=3)
        self.assertEqual((result["need_min"], result["need_max"]), (1, 1))
        self.assertEqual(result["basic"]["paths"][0][1]["departure"], "06:08")
        self.assertEqual(result["basic"]["paths"][0][1]["arrival"], "06:35")
        j[0] = appointment("X", 5, 56, Leg.RELEASE)
        self.assertEqual(demand(j, before_board=3)["need_min"], 2)

    def test_도보는_터미널_환승에만_더한다(self):
        rules = TravelRules()
        for terminal, minutes in (("T1", 30), ("T2", 35)):
            for start, end in (("G", terminal), (terminal, "G")):
                with self.subTest(start=start, end=end):
                    move = reposition(
                        start, end, 540, 540 + minutes, rules, timetable()
                    )
                    if isinstance(move, str):
                        self.fail(move)
                    self.assertEqual(move.arrive, 540 + minutes)
        jobs = [
            appointment("X", 9, leg=Leg.RELEASE),
            appointment("Y", 9, 39, term=Terminal.T2),
        ]
        self.assertEqual(demand(jobs)["need_min"], 2)
        self.assertEqual(demand(jobs, after_board=0)["need_min"], 1)
        jobs[1] = appointment("Y", 9, 40, term=Terminal.T2)
        route = demand(jobs)["basic"]["paths"][0]
        self.assertEqual(route[1]["departure"], "09:13")
        self.assertEqual(route[1]["arrival"], "09:40")
        self.assertEqual(route[1]["finish"], "10:05")

    def test_입고의_촬영시간과_출고의_만차_지연을_중복하지_않는다(self):
        for t, normal, busy in [
            (Terminal.T1, (20, 12), (25, 15)),
            (Terminal.T2, (25, 15), (30, 20)),
        ]:
            j = appointment("I", 9, term=t)
            for k, (duration, drive) in (("basic", normal), ("buffered", busy)):
                for lot in (False, True):
                    with self.subTest(terminal=t, condition=k, full=lot):
                        entry = demand([j], lot_full=lot)[k]["paths"][0][0]
                        self.assertEqual(entry["start"], "09:00")
                        self.assertEqual(entry["finish"], f"09:{duration:02d}")
                        exit_job = demand([replace(j, leg=Leg.RELEASE)], lot_full=lot)[
                            k
                        ]["paths"][0][0]
                        self.assertEqual(
                            exit_job["start"], f"08:{60 - drive - 5 - 10 * lot:02d}"
                        )
                        self.assertEqual(exit_job["finish"], "09:00")

    def test_출고_준비와_만차_지연의_상한을_지키고_혼잡을_한_번만_적용한다(self):
        self.assertRaises(ValueError, TravelRules, preparation=6)
        self.assertRaises(ValueError, TravelRules, full_lot_buffer_minutes=11)
        self.assertRaises(ValueError, TravelRules, preparation=-1)
        self.assertRaises(ValueError, TravelRules, intake_t1=0)
        self.assertRaises(ValueError, TravelRules, yard_shuttle_t2=0)
        r = TravelRules(lot_full=True)
        self.assertEqual(r.busy(), r.busy().busy())
        self.assertEqual(r.lot_delay, 10)
        self.assertEqual(TravelRules().lot_delay, 0)
        self.assertEqual([r.yard_minutes(t) for t in ("T1", "T2")], [30, 35])
        self.assertEqual([r.busy().yard_minutes(t) for t in ("T1", "T2")], [40, 45])

    def test_양방향_정류장별_시간표와_급_표시편을_구분한다(self):
        t = timetable()
        self.assertEqual(
            [len(t.t1_t2), len(t.t2_t1), t.marked_t2_t1], [80, 78, (1408, 1428)]
        )
        for times, gaps in [(t.t1_t2, (9, 20)), (t.t2_t1 + t.marked_t2_t1, (6, 20))]:
            delta = [b - a for a, b in pairwise(times)]
            self.assertEqual((min(delta), max(delta)), gaps)
        j = [
            appointment("X", 23, 9, Leg.RELEASE, Terminal.T2),
            appointment("Y", 23, 58),
        ]
        self.assertEqual(demand(j, allow_special=False)["need_min"], 2)
        result = demand(j)
        self.assertEqual(result["need_min"], 1)
        step = result["basic"]["paths"][0][-1]
        self.assertEqual(step["transfer"], "03-S")
        self.assertEqual(step["departure"], "23:28")
        self.assertEqual(step["arrival"], "23:58")

    def test_마지막_표시편은_도보까지_다음날_00시18분에_도착한다(self):
        t = timetable()
        ready = 23 * 60 + 29
        arrival = 24 * 60 + 18
        move = reposition("T2", "T1", ready, arrival, TravelRules(), t)
        if isinstance(move, str):
            self.fail(move)
        self.assertEqual((move.depart, move.arrive), (23 * 60 + 48, arrival))
        self.assertIsInstance(
            reposition("T2", "T1", ready, 24 * 60, TravelRules(), t), str
        )
        self.assertIsInstance(
            reposition("T2", "T1", move.depart + 1, arrival + 60, TravelRules(), t), str
        )

    def test_좌석_사용량_생략과_오입력을_구분한다(self):
        rules = TravelRules()
        buses = timetable()
        seats = (CompanyTrip("승용차", "OWN", "G", "T1", 300, 312),)
        job = RouteJob("R", Leg.INTAKE, Terminal.T1, 315)
        move = reposition("G", "T1", 300, 315, rules, buses, seats)
        if isinstance(move, str):
            self.fail(move)
        self.assertEqual(move.arrive, 312)
        route = make_route((job,), rules, buses, location="G", begin=300, seats=seats)
        self.assertEqual(route.seats, (0,))
        self.assertIn(
            "소진", reposition("G", "T1", 300, 315, rules, buses, seats, (4,))
        )
        for values in ((0, 0), (-1,), (5,), (True,)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                reposition("G", "T1", 300, 315, rules, buses, seats, values)
            with self.assertRaises(ValueError):
                make_route(
                    (job,),
                    rules,
                    buses,
                    location="G",
                    begin=300,
                    seats=seats,
                    occupied=values,
                )

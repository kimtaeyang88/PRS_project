from dataclasses import replace
from itertools import pairwise
from unittest import TestCase

from features.driver.agent_1.domain.entities import (
    Leg,
    Terminal,
)
from features.driver.agent_1.domain.models import CompanyTrip, RouteJob, TravelRules
from features.driver.agent_1.domain.movement import make_route, reposition
from features.driver.agent_1.domain.timetable import timetable

from .dummy_loader import appointment, demand


class MovementTest(TestCase):
    def test_셔틀을_1분_차이로_놓치면_한_명이_더_필요하다(self):
        j = [
            appointment("X", 6, 5, Leg.RELEASE),
            appointment("Y", 6, 30, term=Terminal.T2),
        ]
        result = demand(j, before_board=3)
        self.assertEqual((result["need_min"], result["need_max"]), (1, 1))
        self.assertEqual(result["basic"]["paths"][0][1]["departure"], "06:08")

        self.assertEqual(result["basic"]["paths"][0][1]["arrival"], "06:25")
        j[0] = appointment("X", 6, 6, Leg.RELEASE)
        self.assertEqual(demand(j, before_board=3)["need_min"], 2)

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
        for kwargs in [
            {"preparation": 6},
            {"full_lot_buffer_minutes": 11},
            {"preparation": -1},
            {"intake_t1": 0},
            {"yard_shuttle_t2": 0},
        ]:
            with self.assertRaises(ValueError):
                TravelRules(**kwargs)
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
            appointment("Y", 23, 48),
        ]
        self.assertEqual(demand(j)["need_min"], 2)
        path = demand(j, allow_special=True)["basic"]["paths"][0]
        self.assertEqual(path[-1]["departure"], "23:28")
        self.assertEqual(path[-1]["arrival"], "23:48")

    def test_좌석_사용량_생략과_오입력을_구분한다(self):
        rules = TravelRules()
        buses = timetable()
        seats = (CompanyTrip("승용차", "OWN", "G", "T1", 300, 312),)
        job = RouteJob("R", Leg.INTAKE, Terminal.T1, 315)
        move = reposition("G", "T1", 300, 315, rules, buses, seats)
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

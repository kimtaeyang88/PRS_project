from unittest import TestCase

from features.driver.agent_1.application.comparison import analyse
from features.driver.agent_1.application.integration import team_scenario
from features.driver.agent_1.domain.entities import (
    DriverAvailability,
    Leg,
    Shift,
    Terminal,
)

from .dummy_loader import DAY, appointment, report


class RosterTest(TestCase):
    def setUp(self):
        self.people = (DriverAvailability("D01", True, Shift.MORNING),)

    def test_교대_공백과_근무_종료_이후_완료를_표시한다(self):
        res = report(
            [
                appointment("X", 11, 45, Leg.RELEASE),
                appointment("Y", 18, 50, term=Terminal.T2),
            ],
            [*self.people, DriverAvailability("D02", True, Shift.AFTERNOON)],
        )
        self.assertEqual(res["forecast"]["by_shift"]["BRIDGE"]["jobs"], 2)
        self.assertEqual(len(res["roster"]["basic"]["unassigned"]), 2)

    def test_혼잡할_때_7시_복귀를_넘기는_회사차는_제외한다(self):
        case = team_scenario(
            [appointment("I", 6, 50)],
            work_date=DAY,
            roster=self.people,
            company_runs=[
                {"vehicle": "승용차", "owner": "S", "depart": "06:33", "terminal": "T1"}
            ],
        )
        self.assertEqual(case.vehicles[-1].arrive, 420)
        self.assertFalse(case.busy_vehicles)
        self.assertTrue(case.busy_warnings)

    def test_회사차가_터미널별_도착_시각과_좌석을_지킨다(self):
        for term, normal, traffic in (
            (Terminal.T1, "05:12", "05:15"),
            (Terminal.T2, "05:15", "05:20"),
        ):
            c = team_scenario(
                [appointment("R", 5, 20, term=term)],
                work_date=DAY,
                roster=self.people,
                company_runs=[
                    {
                        "vehicle": "쏘렌토",
                        "owner": "S",
                        "depart": "05:00",
                        "terminal": term.value,
                    }
                ],
            )
            jobs = analyse(c)["roster"]
            for key, due in (("basic", normal), ("buffered", traffic)):
                self.assertEqual(jobs[key]["paths"][0]["steps"][0]["arrival"], due)
                self.assertEqual(jobs[key]["vehicle_seats"][0]["riders"], 1)

    def test_회사차_두_대로_기사_8명만_이동하고_차주는_빼고_센다(self):
        jobs = [appointment(f"R{i}", 5, 15) for i in range(10)]
        roster = [DriverAvailability(f"D{i}", True) for i in range(10)]
        cars = [
            {"vehicle": car, "depart": "05:00", "owner": f"S{i}", "terminal": "T1"}
            for i, car in enumerate(("승용차", "쏘렌토"))
        ]
        check = report(jobs, roster, company_runs=cars)["roster"]["basic"]
        self.assertEqual(
            (check["available"], check["active"], len(check["unassigned"])), (10, 8, 2)
        )
        self.assertTrue(
            report(
                jobs,
                roster,
                company_runs=cars,
                profiles={f"D{i}": {"location": "T1"} for i in (8, 9)},
            )["roster"]["basic"]["complete"]
        )

    def test_출근표의_기사를_회사차_차주로_다시_세지_않는다(self):
        runs = [
            {"vehicle": "승용차", "owner": "D01", "depart": "05:00", "terminal": "T1"}
        ]
        with self.assertRaises(ValueError):
            team_scenario([], work_date=DAY, roster=self.people, company_runs=runs)

    def test_개인_간격은_해당_기사의_경로만_바꾼다(self):
        jobs = [appointment("I", 9), appointment("O", 9, 47, Leg.RELEASE)]
        basic = report(jobs, self.people)
        slower = report(jobs, self.people, profiles={"D01": {"min_gap_minutes": 11}})
        self.assertEqual(basic["forecast"], slower["forecast"])
        self.assertTrue(basic["roster"]["basic"]["complete"])
        self.assertEqual(len(slower["roster"]["basic"]["unassigned"]), 1)

    def test_회의_예시의_T1_도착_가능_시각으로_검증한다(self):
        jobs = [appointment(f"J{i}", 6, 15) for i in range(3)]
        people = [DriverAvailability(k, True, Shift.MORNING) for k in "ABC"]
        # 공용 스키마 합의 전까지 첫 출근지를 T1으로 지정한 재현이다.
        profiles = {
            k: {"location": "T1", "start": "06:15" if k == "A" else "06:30"}
            for k in "ABC"
        }
        checks = report(jobs, people, profiles=profiles)["roster"]
        for plan in checks.values():
            self.assertEqual([p["driver"] for p in plan["paths"]], ["A"])
            self.assertEqual(len(plan["unassigned"]), 2)
            self.assertEqual(plan["vehicle_seats"], [])

    def test_정규_두_근무조_밖의_예약도_수요에서_없애지_않는다(self):
        people = [*self.people, DriverAvailability("P", True, Shift.AFTERNOON)]
        jobs = [appointment(f"H{hour:02}", hour, 0) for hour in range(24)]
        data = report(jobs, people)
        f = data["forecast"]
        self.assertEqual(f["workload_summary"]["total"], 24)
        self.assertEqual(
            [f["by_shift"][k]["jobs"] for k in ("AM", "PM", "BRIDGE")], [6, 6, 12]
        )
        for plan in data["roster"].values():
            assigned = [s["job"] for p in plan["paths"] for s in p["steps"]]
            missing = [j["job"] for j in plan["unassigned"]]
            self.assertCountEqual(
                assigned + missing, [f"H{h:02}/INTAKE" for h in range(24)]
            )
            self.assertTrue(
                {
                    "H00/INTAKE",
                    "H05/INTAKE",
                    "H11/INTAKE",
                    "H13/INTAKE",
                    "H19/INTAKE",
                    "H23/INTAKE",
                }
                <= set(missing)
            )

    def test_새벽_출고는_차고지_준비부터_입고는_터미널_도착부터(self):
        for terminal, begin in ((Terminal.T1, "04:43"), (Terminal.T2, "04:40")):
            job = appointment("R", 5, 0, Leg.RELEASE, terminal)
            early = report([job], self.people)
            self.assertEqual(early["forecast"]["basic"]["paths"][0][0]["start"], begin)
            self.assertFalse(early["roster"]["basic"]["complete"])
            worker = [DriverAvailability("P", True, Shift.ALL_DAY)]
            self.assertTrue(
                report(
                    [job], worker, profiles={"P": {"start": begin, "location": "G"}}
                )["roster"]["basic"]["complete"]
            )
            arrival = appointment("I", 5, 0, term=terminal)
            self.assertFalse(
                report([arrival], self.people)["roster"]["basic"]["complete"]
            )
            self.assertTrue(
                report(
                    [arrival], self.people, profiles={"D01": {"location": terminal}}
                )["roster"]["basic"]["complete"]
            )

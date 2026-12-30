from unittest import TestCase

from features.driver.application.headcount.comparison import analyse
from features.driver.application.headcount.integration import team_scenario
from features.driver.domain.driver import DriverAvailability
from features.driver.domain.enums import Leg, Shift, Terminal
from tests.features.driver.application.headcount.dummy_loader import (
    DAY,
    appointment,
    report,
)


class RosterTest(TestCase):
    def setUp(self):
        self.people = (DriverAvailability("D01", True, Shift.MORNING),)

    def test_교대_경계를_가로지르는_예약과_근무_종료_이후_완료를_표시한다(self):
        # 오전·오후 경계는 12:00이다. 출고 12:10은 11:53~12:10이라 경계를 가로질러 어느 근무조에도 안 들고,
        # 입고 T2 18:50은 18:50~19:15라 오후 근무 종료(19:00) 뒤에 끝난다.
        res = report(
            [
                appointment("X", 12, 10, Leg.RELEASE),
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

    def company(self, *runs):
        """(출발, 목적지) 순서대로 승용차 한 대의 운행표를 만든다."""
        return team_scenario(
            [],
            work_date=DAY,
            roster=self.people,
            company_runs=[
                {
                    "vehicle": "승용차",
                    "owner": "S",
                    "depart": depart,
                    "terminal": terminal,
                }
                for depart, terminal in runs
            ],
        )

    def test_회사차는_5시부터_출발한다(self):
        self.assertEqual(self.company(("05:00", "T1")).vehicles[0].depart, 300)
        with self.assertRaisesRegex(ValueError, "회사차 05~07"):
            self.company(("04:59", "T1"))

    def test_회사차는_7시까지_차고지로_돌아온다(self):
        # T1 왕복은 12분 + 정차 3분 + 12분, T2 왕복은 15분 + 정차 3분 + 15분이다.
        for terminal, last, late in (
            ("T1", "06:33", "06:34"),
            ("T2", "06:27", "06:28"),
        ):
            with self.subTest(terminal=terminal):
                self.assertEqual(
                    self.company((last, terminal)).vehicles[-1].arrive, 420
                )
                with self.assertRaisesRegex(ValueError, "회사차 05~07"):
                    self.company((late, terminal))

    def test_같은_회사차는_돌아온_뒤에_다시_출발한다(self):
        case = self.company(("05:27", "T1"), ("05:00", "T1"))
        self.assertEqual([trip.depart for trip in case.vehicles], [300, 315, 327, 342])
        with self.assertRaisesRegex(ValueError, "운행 중복"):
            self.company(("05:00", "T1"), ("05:26", "T1"))

    def test_오전_오후_기사는_근무조_시간_안에서만_근무한다(self):
        for shift, inside, outside in (
            (
                Shift.MORNING,
                ("05:00", "12:00"),
                (("04:59", "12:00"), ("05:00", "12:01")),
            ),
            (
                Shift.AFTERNOON,
                ("12:00", "19:00"),
                (("11:59", "19:00"), ("12:00", "19:01")),
            ),
        ):
            # 결근한 기사의 잘못된 근무 시간도 입력 오류로 알린다.
            for available in (True, False):
                people = [DriverAvailability("D", available, shift)]
                with self.subTest(shift=shift, available=available):
                    start, end = inside
                    report([], people, profiles={"D": {"start": start, "end": end}})
                    for start, end in outside:
                        with self.assertRaisesRegex(ValueError, "근무 범위 초과"):
                            report(
                                [], people, profiles={"D": {"start": start, "end": end}}
                            )
        # 종일 기사는 근무조 경계 밖의 시간도 지정할 수 있다.
        report(
            [],
            [DriverAvailability("D", True)],
            profiles={"D": {"start": "04:00", "end": "20:00"}},
        )

    def test_근무_시작은_종료보다_빠르고_출근지는_정해진_곳이다(self):
        people = [DriverAvailability("D", True)]
        for profile in (
            {"start": "10:00", "end": "10:00"},
            {"start": "10:01", "end": "10:00"},
            {"location": "T3"},
        ):
            with (
                self.subTest(profile=profile),
                self.assertRaisesRegex(ValueError, "시작·종료와 출근지"),
            ):
                report([], people, profiles={"D": profile})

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
        # 입고 T1은 정시부터 20분이라 오전은 5~11시(7건), 오후는 12~18시(7건), 나머지 10건(0~4시, 19~23시)은 그 밖이다.
        self.assertEqual(
            [f["by_shift"][k]["jobs"] for k in ("AM", "PM", "BRIDGE")], [7, 7, 10]
        )
        for plan in data["roster"].values():
            assigned = [s["job"] for p in plan["paths"] for s in p["steps"]]
            missing = [j["job"] for j in plan["unassigned"]]
            self.assertCountEqual(
                assigned + missing, [f"H{h:02}/INTAKE" for h in range(24)]
            )
            # 근무조 밖(0~4시, 19~23시)과 출근 전에 도착해야 하는 5시, 오후 근무 시작 전에 도착해야 하는 12시는 못 맡는다.
            self.assertTrue(
                {
                    "H00/INTAKE",
                    "H05/INTAKE",
                    "H12/INTAKE",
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

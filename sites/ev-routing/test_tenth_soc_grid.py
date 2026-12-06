"""Small, analytic Ray EV cases for the 0.1-percentage-point SOC grid."""

from fractions import Fraction
from functools import partial
import unittest

from multi_stop_optimizer import optimize, optimize_incremental
from run_battery_sensitivity import validate_plan


SOLVERS = (("dijkstra", optimize), ("astar", partial(optimize, algorithm="astar")),
           ("incremental", optimize_incremental))
ONE_TENTH = Fraction(1, 10)
KWH_PER_TENTH = Fraction("35.2") / 1000
KM_PER_TENTH = KWH_PER_TENTH * Fraction("5.1")
STATION = {"name": "Test station", "stationId": "s", "powerKw": 100, "waitSeconds": 23}


def leg(a, b, km, seconds=10):
    return {"from": a, "to": b, "distanceKm": float(km), "driveSeconds": seconds}


def graph(start, legs, stations=None, grid=0.1):
    return {
        "origin": "o", "destination": "d", "initialSocPercent": start,
        "stations": stations or {}, "legs": legs,
        "batteryModel": {"socStepPercent": grid, "chargeArrivalReservePercent": 5,
                         "chargingCurve": "taper-sensitivity"},
    }


class TenthSocGridTest(unittest.TestCase):
    def results(self, problem):
        for solver, run in SOLVERS:
            trace = []
            result = run(problem, trace=trace)
            with self.subTest(solver=solver, start=problem["initialSocPercent"],
                              grid=problem["batteryModel"]["socStepPercent"]):
                validate_plan(problem, None, result)
                for event in trace:
                    for key in ("socPercent", "departureSocPercent", "fromSocPercent"):
                        value = event[key]
                        if value is not None:
                            self.assertEqual(Fraction(str(value)) % ONE_TENTH, 0, (key, value))
            yield result

    def test_distance_ceil_at_and_around_exact_grid_boundaries(self):
        tiny = Fraction(1, 10**10)
        for initial, budget in ((5.1, 1), (6.3, 13), (100, 950)):
            boundary = budget * KM_PER_TENTH
            for off, can_arrive in ((-tiny, True), (0, True), (tiny, False)):
                with self.subTest(budget=budget, offset=off):
                    for result in self.results(graph(initial, [leg("o", "d", boundary + off)])):
                        self.assertEqual(result["available"], can_arrive)
                        if can_arrive:
                            self.assertEqual(result["arrivalSocPercent"], 5)

    def test_each_leg_is_rounded_separately(self):
        # Each road costs one tenth even though the two raw consumptions sum to less than one.
        roads = [leg("o", "x", 0.02), leg("x", "d", 0.02)]
        for initial, available in ((5.1, False), (5.2, True)):
            for result in self.results(graph(initial, roads)):
                self.assertEqual(result["available"], available)
                if available:
                    self.assertEqual([step["arrivalSocPercent"] for step in result["steps"]], [5.1, 5])

    def test_charging_stop_reserve_is_inclusive_and_wait_is_paid_once(self):
        roads = [leg("o", "s", KM_PER_TENTH), leg("s", "d", 5 * KM_PER_TENTH)]
        for initial, allowed in ((5.0, False), (5.1, True)):
            for result in self.results(graph(initial, roads, {"s": STATION})):
                self.assertEqual(result["available"], allowed)
                if not allowed:
                    continue
                self.assertEqual((result["chargingStops"], result["waitSeconds"]), (1, 23))
                last = result["steps"][1]
                self.assertEqual((last["startSocPercent"], last["departureSocPercent"],
                                  result["arrivalSocPercent"]), (5, 5.5, 5))
                actual = Fraction(int(result["totalTimeTicks"]), int(result["ticksPerSecond"]))
                self.assertEqual(actual, 20 + 23 + 5 * KWH_PER_TENTH * 3600 / 37)

    def test_taper_crosses_thresholds_one_tenth_on_each_side(self):
        for initial, target_tenths, first_kw, second_kw in ((79.9, 801, 37, 25), (89.9, 901, 25, 15)):
            km = (target_tenths - 50) * KM_PER_TENTH
            for result in self.results(graph(initial, [leg("o", "d", km)], {"o": STATION})):
                self.assertTrue(result["available"])
                self.assertEqual(result["chargingStops"], 1)
                step = result["steps"][0]
                self.assertEqual(step["startSocPercent"], initial)
                self.assertEqual(step["departureSocPercent"], target_tenths / 10)
                self.assertEqual(step["arrivalSocPercent"], 5)
                self.assertEqual(Fraction(str(step["charge"]["energyKwh"])), 2 * KWH_PER_TENTH)
                actual = Fraction(int(result["totalTimeTicks"]), int(result["ticksPerSecond"]))
                self.assertEqual(actual, 10 + 23 + KWH_PER_TENTH * 3600 / first_kw
                                                   + KWH_PER_TENTH * 3600 / second_kw)

    def test_finer_grid_can_unlock_a_faster_road_combination(self):
        roads = [leg("o", "x", 4 * KM_PER_TENTH, 30), leg("x", "d", 6 * KM_PER_TENTH, 30),
                 leg("o", "d", 1.5, 100)]
        for grid, seconds, hops in ((1, 100, 1), (0.5, 100, 1), (0.1, 60, 2)):
            for result in self.results(graph(6, roads, grid=grid)):
                self.assertEqual((result["totalSeconds"], len(result["steps"])), (seconds, hops))

    def test_initial_soc_must_be_in_range_and_on_selected_grid(self):
        for start, grid in ((-0.1, 0.1), (100.1, 0.1), (1.05, 0.1), (13.1, 0.5), (0.5, 1)):
            for name, run in SOLVERS:
                with self.subTest(solver=name, start=start, grid=grid), self.assertRaises(ValueError):
                    run(graph(start, [leg("o", "d", 0.01)], grid=grid))


if __name__ == "__main__":
    unittest.main()

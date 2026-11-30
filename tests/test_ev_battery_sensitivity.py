"""Small analytic paths exercise reserve, exact taper integration and half-grid replay."""

from fractions import Fraction
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sites" / "ev-routing"))
from multi_stop_optimizer import VEHICLE, optimize, optimize_incremental
from run_battery_sensitivity import validate_plan


def leg(a, b, use_percent):
    # Each requested integer/half-integer consumption lies strictly inside its rounding bin.
    km = (use_percent - 0.01) * VEHICLE.battery_kwh / 100 / (1000 * VEHICLE.energy_per_m)
    return {"from": a, "to": b, "distanceKm": km, "driveSeconds": 60}


def problem(stations, legs, start, reserve=5, curve="taper-sensitivity", grid=1):
    return {"origin": "o", "destination": "d", "initialSocPercent": start,
            "stations": {k: {"name": k, "stationId": k, "powerKw": power, "waitSeconds": 120}
                         for k, power in stations.items()}, "legs": legs,
            "batteryModel": {"chargeArrivalReservePercent": reserve, "chargingCurve": curve, "socStepPercent": grid}}


class BatterySensitivityTests(unittest.TestCase):
    def solve(self, data, **options):
        results = []
        for solve in (optimize, lambda p, **kwargs: optimize(p, algorithm="astar", **kwargs), optimize_incremental):
            trace = []
            result = solve(data, trace=trace, **options)
            result["trace"] = trace
            validate_plan(data, None, result)
            results.append(result)
        objectives = {(r["available"], r.get("totalTimeTicks"), r.get("chargingStops")) for r in results}
        self.assertEqual(len(objectives), 1)
        return results

    def test_low_soc_can_pass_station_but_cannot_begin_charging(self):
        p = problem({"s": 50}, [leg("o", "s", 4), leg("s", "d", 90)], 8)
        self.assertFalse(self.solve(p)[0]["available"])
        p["batteryModel"]["chargeArrivalReservePercent"] = 0
        self.assertTrue(self.solve(p)[0]["available"])
        # The stronger reserve is tested at a charging visit, not at a drive-through station.
        p = problem({"s": 50}, [leg("o", "s", 3), leg("s", "d", 1)], 9, reserve=8)
        r = self.solve(p)[0]
        self.assertEqual(r["arrivalSocPercent"], 5)
        self.assertEqual(r["chargingStops"], 0)

    def test_start_parked_at_charger_needs_no_arrival_reserve(self):
        p = problem({"o": 50}, [leg("o", "d", 2)], 0)
        for plan in self.solve(p):
            self.assertEqual(plan["steps"][0]["departureSocPercent"], 7)
            self.assertEqual(plan["chargingStops"], 1)

    def test_taper_boundary_and_single_wait(self):
        p = problem({"s": 50}, [leg("o", "s", 1), leg("s", "d", 90)], 80)
        base, _, inc = self.solve(p)
        self.assertEqual(base["steps"][1]["startSocPercent"], 79)
        self.assertEqual(base["steps"][1]["departureSocPercent"], 95)
        self.assertEqual(base["waitSeconds"], 120)
        kwh = Fraction("0.352")
        seconds = kwh * 3600 * (Fraction(1, 37) + Fraction(10, 25) + Fraction(5, 15))
        self.assertEqual(base["chargeSeconds"], round(float(seconds), 2))
        self.assertTrue(any(r["action"] == "charge-continue" for r in inc["trace"]))
        p["stations"]["s"]["powerKw"] = 7
        slow = self.solve(p)[0]
        self.assertEqual(slow["chargeSeconds"], round(float(kwh * 3600 * 16 / 7), 2))

    def test_grid_units_remain_percent_in_itinerary_and_trace(self):
        p = problem({"s": 50}, [leg("o", "s", 2.5), leg("s", "d", 4.5)], 8.5, grid=0.5)
        inc = self.solve(p)[-1]
        self.assertEqual(inc["steps"][0]["arrivalSocPercent"], 6.0)
        self.assertEqual(inc["steps"][1]["departureSocPercent"], 9.5)
        self.assertEqual(inc["steps"][1]["charge"]["energyKwh"], 1.232)
        self.assertEqual(inc["chargingStops"], 1)
        self.assertTrue(any(r["socPercent"] == 6.5 and r["action"] == "charge-start" for r in inc["trace"]))

    def test_no_stops_and_invalid_inputs(self):
        p = problem({"s": 50}, [leg("o", "s", 4), leg("s", "d", 90)], 13)
        self.assertFalse(self.solve(p, max_stops=0)[0]["available"])
        for key, invalid in (("chargingCurve", "unknown"), ("chargeArrivalReservePercent", -3), ("socStepPercent", 0)):
            with self.subTest(key=key):
                p2 = {**p, "batteryModel": {**p["batteryModel"], key: invalid}}
                with self.assertRaises(ValueError):
                    optimize(p2)


if __name__ == "__main__":
    unittest.main()
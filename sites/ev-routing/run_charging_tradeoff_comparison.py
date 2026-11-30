"""Compare travel time and estimated charging cost on fixed EV route networks."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from statistics import mean, median

from charging_price_data import (
    DEFAULT_CHARGER_PATH,
    TARIFF_AS_OF,
    TARIFF_OPERATOR,
    TARIFF_PAYMENT_PROFILE,
    TARIFF_SOURCE_URL,
    TARIFF_TIERS,
    load_chargers,
)
from charging_tradeoff_optimizer import optimize_tradeoffs
from multi_stop_optimizer import ARRIVAL_RESERVE_PERCENT, VEHICLE
from route_engine import SEEDS
from run_multi_stop_benchmark import benchmark_inputs, compact_route


POLICIES = ("fastest", "cheapest", "withinAllowance")


def compare_case(case, problem, chargers, allowance_seconds):
    scenarios = []
    for seed in (None, *SEEDS):
        result = optimize_tradeoffs(problem, chargers, seed=seed, time_allowance_seconds=allowance_seconds)
        plans = {}
        for policy in POLICIES:
            route = result[policy]
            plans[policy] = {**compact_route(route), "totalCostWon": route["totalCostWon"]} if route else None

        if any(plans.values()):
            if not all(plans.values()):
                raise ValueError(f"Policies disagree about reachability for {case['tripId']}, seed {seed}")
            fastest, cheapest, within = (plans[policy] for policy in POLICIES)
            if not (fastest["totalSeconds"] <= within["totalSeconds"] <= cheapest["totalSeconds"]):
                raise ValueError(f"Invalid time ranking for {case['tripId']}, seed {seed}")
            if not (cheapest["totalCostWon"] <= within["totalCostWon"] <= fastest["totalCostWon"]):
                raise ValueError(f"Invalid cost ranking for {case['tripId']}, seed {seed}")
            if round(within["totalSeconds"] - fastest["totalSeconds"], 2) > allowance_seconds:
                raise ValueError(f"Plan exceeded the time allowance for {case['tripId']}, seed {seed}")

        scenarios.append({"seed": seed, "plans": plans})
    return {**case, "scenarios": scenarios}


def charging_plan(route):
    return tuple((stop["stationId"], stop["chargerId"], stop["energyKwh"]) for stop in route["stops"])


def compare_with_fastest(rows, policy):
    comparisons = []
    for case, scenario in rows:
        fastest, alternative = (scenario["plans"][key] for key in ("fastest", policy))
        if fastest is None or alternative is None:
            continue
        comparisons.append({
            **{key: case[key] for key in ("dataset", "networkId", "tripId", "originName", "destinationName", "socPercent")},
            "seed": scenario["seed"],
            "savedWon": round(fastest["totalCostWon"] - alternative["totalCostWon"], 2),
            "addedSeconds": round(alternative["totalSeconds"] - fastest["totalSeconds"], 2),
            "differentRoadNodes": fastest["nodes"] != alternative["nodes"],
            "differentStations": [stop["stationId"] for stop in fastest["stops"]]
            != [stop["stationId"] for stop in alternative["stops"]],
            "differentChargingPlan": charging_plan(fastest) != charging_plan(alternative),
            "differentStopCount": len(fastest["stops"]) != len(alternative["stops"]),
        })
    savings = [row for row in comparisons if row["savedWon"] > 0]
    return {
        "comparableScenarios": len(comparisons),
        "cheaperScenarios": len(savings),
        "differentRoadNodes": sum(row["differentRoadNodes"] for row in comparisons),
        "differentStations": sum(row["differentStations"] for row in comparisons),
        "differentChargingPlan": sum(row["differentChargingPlan"] for row in comparisons),
        "differentStopCount": sum(row["differentStopCount"] for row in comparisons),
        "meanSavedWon": round(mean(row["savedWon"] for row in comparisons), 2) if comparisons else None,
        "meanAddedSeconds": round(mean(row["addedSeconds"] for row in comparisons), 2) if comparisons else None,
        "medianSavedWonWhenCheaper": round(median(row["savedWon"] for row in savings), 2) if savings else None,
        "medianAddedSecondsWhenCheaper": round(median(row["addedSeconds"] for row in savings), 2) if savings else None,
        "largestSaving": max(savings, key=lambda row: row["savedWon"], default=None),
    }


def summarize(rows):
    stats = {
        "scenarioCount": len(rows),
        "feasibleScenarios": sum(scenario["plans"]["fastest"] is not None for _, scenario in rows),
        "policies": {},
    }
    for policy in POLICIES:
        plans = [scenario["plans"][policy] for _, scenario in rows if scenario["plans"][policy] is not None]
        stats["policies"][policy] = {
            "meanTotalSeconds": round(mean(route["totalSeconds"] for route in plans), 2) if plans else None,
            "meanCostWon": round(mean(route["totalCostWon"] for route in plans), 2) if plans else None,
            "multiChargeScenarios": sum(len(route["stops"]) > 1 for route in plans),
        }
    stats["vsFastest"] = {policy: compare_with_fastest(rows, policy) for policy in POLICIES[1:]}
    return stats


def wait_sensitivity(cases):
    counts = {}
    for policy in POLICIES:
        different_stations = different_chargers = 0
        for case in cases:
            routes = [scenario["plans"][policy] for scenario in case["scenarios"]
                      if scenario["seed"] is not None and scenario["plans"][policy] is not None]
            charger_sequences = {tuple((stop["stationId"], stop["chargerId"]) for stop in route["stops"])
                                 for route in routes}
            station_sequences = {tuple(station for station, _ in sequence) for sequence in charger_sequences}
            different_chargers += len(charger_sequences) > 1
            different_stations += len(station_sequences) > 1
        counts[policy] = {"differentStationSequence": different_stations,
                          "differentChargerSequence": different_chargers}
    return {"tripSocCount": len(cases), "policies": counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("networks", type=Path, nargs="+")
    parser.add_argument("--chargers", type=Path, default=DEFAULT_CHARGER_PATH)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--time-allowance-seconds", type=int, default=300)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.workers < 1 or args.time_allowance_seconds < 0:
        parser.error("workers must be positive and time allowance must be nonnegative")

    matrix = list(benchmark_inputs(args.networks))
    if not matrix:
        parser.error("no benchmark cases were supplied")
    source = load_chargers(args.chargers)
    station_ids = {
        str(station.get("stationId", node))
        for _, problem in matrix for node, station in problem["stations"].items()
    }
    missing = station_ids - source.keys()
    if missing:
        parser.error(f"no charger records for candidate stations: {', '.join(sorted(missing))}")
    chargers = {station_id: source[station_id] for station_id in sorted(station_ids)}

    completed = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = {
            pool.submit(compare_case, case, problem, chargers, args.time_allowance_seconds): index
            for index, (case, problem) in enumerate(matrix)
        }
        for finished in as_completed(jobs):
            completed[jobs[finished]] = finished.result()
            if len(completed) % 10 == 0 or len(completed) == len(matrix):
                print(f"{len(completed)}/{len(matrix)} trip and SOC settings evaluated", flush=True)
    cases = [completed[index] for index in range(len(matrix))]
    rows = [(case, scenario) for case in cases for scenario in case["scenarios"]]
    output = {
        "settings": {
            "vehicle": VEHICLE.name,
            "batteryKwh": VEHICLE.battery_kwh,
            "powerLimitKw": VEHICLE.power_limit_kw,
            "efficiencyKmPerKwh": 1 / (1_000 * VEHICLE.energy_per_m),
            "arrivalReservePercent": ARRIVAL_RESERVE_PERCENT,
            "socStepPercent": 1,
            "timeAllowanceSeconds": args.time_allowance_seconds,
            "scenarios": [None, *SEEDS],
            "waitModel": "Zero wait or a deterministic wait for each station and charger ID, shared by all policies.",
            "tariff": {
                "operator": TARIFF_OPERATOR,
                "paymentProfile": TARIFF_PAYMENT_PROFILE,
                "asOf": TARIFF_AS_OF,
                "sourceUrl": TARIFF_SOURCE_URL,
                "tiers": [{"ratedKwBelow": upper, "wonPerKwh": price / 10} for upper, price in TARIFF_TIERS],
                "priceBasis": "Estimated charging cost under the published guide; tariff uses rated charger power.",
            },
            "connectorCompatibility": "Charger records are treated as compatible with the modeled vehicle.",
            "candidateStations": len(chargers),
            "candidateChargers": sum(map(len, chargers.values())),
        },
        "summary": {
            "overall": summarize(rows),
            "zeroWait": summarize([(case, scenario) for case, scenario in rows if scenario["seed"] is None]),
            "seededWait": summarize([(case, scenario) for case, scenario in rows if scenario["seed"] is not None]),
            "bySeed": [
                {"seed": seed, **summarize([(case, scenario) for case, scenario in rows if scenario["seed"] == seed])}
                for seed in (None, *SEEDS)
            ],
            "waitSensitivity": wait_sensitivity(cases),
        },
        "cases": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.output, flush=True)


if __name__ == "__main__":
    main()

"""Compare one-stop and multi-stop Ray EV plans on fixed OSM road-leg networks."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from statistics import mean, median

from multi_stop_optimizer import ARRIVAL_RESERVE_PERCENT, VEHICLE, optimize
from route_engine import SEEDS


def benchmark_inputs(paths):
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        for network in data["networks"]:
            endpoints = {trip[side] for trip in network["trips"] for side in ("origin", "destination")}
            if endpoints.intersection(network["stations"]):
                raise ValueError(f"{network['id']} must use separate charging and endpoint nodes")
            stations = {node: {**station, "waitSeconds": 0} for node, station in network["stations"].items()}
            for trip in network["trips"]:
                origin, destination = trip["origin"], trip["destination"]
                if origin == destination:
                    raise ValueError(f"{trip['id']} must have different endpoints")
                other_endpoints = endpoints - {origin, destination}
                # Endpoint anchors can begin or end a trip. Transfer is through station anchors.
                legs = [
                    leg for leg in network["legs"]
                    if leg["from"] not in other_endpoints and leg["to"] not in other_endpoints
                    and leg["from"] != destination and leg["to"] != origin
                ]
                problem = {"origin": origin, "destination": destination, "stations": stations, "legs": legs}
                for soc in trip["socLevels"]:
                    case = {
                        "dataset": path.name,
                        "networkId": network["id"],
                        "tripId": trip["id"],
                        "category": trip["category"],
                        "originName": trip["originName"],
                        "destinationName": trip["destinationName"],
                        "socPercent": soc,
                        "roadLegCount": len(legs),
                    }
                    yield case, {**problem, "initialSocPercent": soc}


def compact_route(result):
    if not result["available"]:
        return None
    return {
        **{key: result[key] for key in (
            "totalSeconds", "driveSeconds", "waitSeconds", "chargeSeconds",
            "totalDistanceKm", "arrivalSocPercent",
        )},
        "nodes": [result["origin"], *(step["to"] for step in result["steps"])],
        "stops": [
            {
                **step["charge"],
                "arrivalSocPercent": step["startSocPercent"],
                "departureSocPercent": step["departureSocPercent"],
            }
            for step in result["steps"] if step["charge"] is not None
        ],
    }


def compare_case(case, problem):
    scenarios = []
    for seed in (None, *SEEDS):
        one = compact_route(optimize(problem, max_stops=1, seed=seed))
        multi = compact_route(optimize(problem, seed=seed))
        saving = round(one["totalSeconds"] - multi["totalSeconds"], 2) if one and multi else None
        if (one and not multi) or (saving is not None and saving < 0):
            raise ValueError(f"Removing the stop limit worsened {case['tripId']} at seed {seed}")
        if one and len(one["stops"]) > 1:
            raise ValueError(f"One-stop itinerary exceeded its limit for {case['tripId']}")
        if multi and (one is None or saving > 0) and len(multi["stops"]) < 2:
            raise ValueError(f"The multi-stop result should be feasible under both limits for {case['tripId']}")
        scenarios.append({"seed": seed, "oneStop": one, "multiStop": multi, "savingSeconds": saving})
    for strategy in ("oneStop", "multiStop"):
        if len({scenario[strategy] is not None for scenario in scenarios}) != 1:
            raise ValueError(f"Fixed waits changed reachability for {case['tripId']}")
    return {**case, "scenarios": scenarios}


def time_summary(cases, *, zero_wait):
    pairs = [
        (case, scenario) for case in cases for scenario in case["scenarios"]
        if (scenario["seed"] is None) == zero_wait and scenario["savingSeconds"] is not None
    ]
    savings = [scenario["savingSeconds"] for _, scenario in pairs]
    positives = [saving for saving in savings if saving > 0]
    largest = None
    if positives:
        case, scenario = max(pairs, key=lambda pair: pair[1]["savingSeconds"])
        largest = {
            **{key: case[key] for key in ("tripId", "originName", "destinationName", "socPercent")},
            "seed": scenario["seed"],
            "savingSeconds": scenario["savingSeconds"],
        }
    return {
        "comparableScenarios": len(savings),
        "improvedScenarios": len(positives),
        "meanSavingSeconds": round(mean(savings), 2) if savings else None,
        "medianSavingSeconds": round(median(savings), 2) if savings else None,
        "largestSaving": largest,
    }


def summarize(cases):
    outcomes = [case["scenarios"][0] for case in cases]
    seeded_stop_counts = Counter()
    seed_sensitive = 0
    for case in cases:
        sequences = set()
        for scenario in case["scenarios"][1:]:
            if result := scenario["multiStop"]:
                seeded_stop_counts[len(result["stops"])] += 1
                sequences.add(tuple(stop["stationId"] for stop in result["stops"]))
        seed_sensitive += len(sequences) > 1
    return {
        "tripCount": len({(case["originName"], case["destinationName"]) for case in cases}),
        "networkTripCount": len({(case["dataset"], case["networkId"], case["tripId"]) for case in cases}),
        "tripSocCount": len(cases),
        "scenarioCount": sum(len(case["scenarios"]) for case in cases),
        "oneStopSuccess": sum(row["oneStop"] is not None for row in outcomes),
        "multiStopSuccess": sum(row["multiStop"] is not None for row in outcomes),
        "newlyFeasible": sum(row["oneStop"] is None and row["multiStop"] is not None for row in outcomes),
        "seededStopCounts": dict(sorted(seeded_stop_counts.items())),
        "changesStationSequenceWithSeed": seed_sensitive,
        "zeroWait": time_summary(cases, zero_wait=True),
        "seededWait": time_summary(cases, zero_wait=False),
    }


def summarize_groups(cases, key):
    groups = defaultdict(list)
    for case in cases:
        groups[case[key]].append(case)
    return {label: summarize(group) for label, group in groups.items()}


def summarize_seeds(cases):
    rows = []
    for index, seed in enumerate((None, *SEEDS)):
        scenarios = [case["scenarios"][index] for case in cases]
        savings = [result["savingSeconds"] for result in scenarios if result["savingSeconds"] is not None]
        rows.append({
            "seed": seed,
            "oneStopSuccess": sum(result["oneStop"] is not None for result in scenarios),
            "multiStopSuccess": sum(result["multiStop"] is not None for result in scenarios),
            "comparableScenarios": len(savings),
            "improvedScenarios": sum(saving > 0 for saving in savings),
            "meanSavingSeconds": round(mean(savings), 2) if savings else None,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("networks", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    matrix = list(benchmark_inputs(args.networks))
    if not matrix:
        parser.error("no benchmark cases were supplied")

    completed = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = {pool.submit(compare_case, *task): index for index, task in enumerate(matrix)}
        for finished in as_completed(jobs):
            case = finished.result()
            completed[jobs[finished]] = case
            if len(completed) % 10 == 0 or len(completed) == len(matrix):
                print(f"{len(completed)}/{len(matrix)} trip and SOC settings evaluated", flush=True)
    cases = [completed[index] for index in range(len(matrix))]

    output = {
        "settings": {
            "vehicle": VEHICLE.name,
            "batteryKwh": VEHICLE.battery_kwh,
            "efficiencyKmPerKwh": 1 / (1_000 * VEHICLE.energy_per_m),
            "powerLimitKw": VEHICLE.power_limit_kw,
            "arrivalReservePercent": ARRIVAL_RESERVE_PERCENT,
            "socStepPercent": 1,
            "comparisonMaxStops": {"oneStop": 1, "multiStop": None},
            "scenarios": [None, *SEEDS],
        },
        "summary": {
            "overall": summarize(cases),
            "byDataset": summarize_groups(cases, "dataset"),
            "byCategory": summarize_groups(cases, "category"),
            "bySeed": summarize_seeds(cases),
        },
        "cases": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.output, flush=True)


if __name__ == "__main__":
    main()

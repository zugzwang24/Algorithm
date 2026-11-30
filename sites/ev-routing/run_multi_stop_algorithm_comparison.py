"""Compare three searches on the same multi-stop Ray EV charging graphs."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from statistics import mean, median

from multi_stop_optimizer import ALGORITHMS, ARRIVAL_RESERVE_PERCENT, VEHICLE, optimize
from route_engine import SEEDS
from run_multi_stop_benchmark import benchmark_inputs, compact_route


def compare_case(case, problem):
    scenarios = []
    for seed in (None, *SEEDS):
        baseline = optimize(problem, seed=seed, algorithm="dijkstra")
        optimum = baseline.get("totalSeconds")
        results = {"dijkstra": baseline}
        for algorithm in ALGORITHMS[1:]:
            result = optimize(problem, seed=seed, algorithm=algorithm)
            elapsed = result.get("totalSeconds")
            label = f"{algorithm} on {case['tripId']} at {case['socPercent']}%, seed {seed}"
            if algorithm == "astar":
                objective = (elapsed, result.get("chargingStops"))
                reference = (optimum, baseline.get("chargingStops"))
                if objective != reference:
                    raise ValueError(f"A* did not match Dijkstra for {label}: {objective} != {reference}")
            if elapsed is not None and (optimum is None or elapsed < optimum):
                raise ValueError(f"Found a trip earlier than the Dijkstra optimum for {label}")
            results[algorithm] = result

        scenarios.append({
            "seed": seed,
            "algorithms": {
                algorithm: {
                    "available": result["available"],
                    "expandedStates": result["expandedStates"],
                    "gapSeconds": round(result["totalSeconds"] - optimum, 2) if result["available"] else None,
                    "route": compact_route(result),
                }
                for algorithm, result in results.items()
            },
        })
    return {**case, "scenarios": scenarios}


def algorithm_summary(rows, algorithm):
    results = [scenario["algorithms"][algorithm] for _, scenario in rows]
    feasible = [result for result in results if result["available"]]
    gaps = [result["gapSeconds"] for result in feasible]
    positive_gaps = [gap for gap in gaps if gap > 0]
    worst_case = None
    if positive_gaps:
        case, scenario = max(
            ((case, scenario) for case, scenario in rows if scenario["algorithms"][algorithm]["available"]),
            key=lambda pair: pair[1]["algorithms"][algorithm]["gapSeconds"],
        )
        reference = scenario["algorithms"]
        worst_case = {
            **{key: case[key] for key in ("dataset", "tripId", "originName", "destinationName", "socPercent")},
            "seed": scenario["seed"],
            "gapSeconds": reference[algorithm]["gapSeconds"],
            "route": reference[algorithm]["route"],
            "dijkstraRoute": reference["dijkstra"]["route"],
        }

    state_counts = [result["expandedStates"] for result in results]
    return {
        "successfulScenarios": len(feasible),
        "optimalScenarios": gaps.count(0),
        "suboptimalScenarios": len(positive_gaps),
        "meanTripSeconds": round(mean(result["route"]["totalSeconds"] for result in feasible), 2) if feasible else None,
        "meanGapSeconds": round(mean(gaps), 2) if gaps else None,
        "medianGapSeconds": round(median(gaps), 2) if gaps else None,
        "meanPositiveGapSeconds": round(mean(positive_gaps), 2) if positive_gaps else None,
        "maxGapSeconds": max(gaps, default=None),
        "worstCase": worst_case,
        "totalExpandedStates": sum(state_counts),
        "meanExpandedStates": round(mean(state_counts), 2) if state_counts else None,
    }


def summarize_scenarios(rows):
    return {
        "scenarioCount": len(rows),
        "algorithms": {algorithm: algorithm_summary(rows, algorithm) for algorithm in ALGORITHMS},
        "dijkstraAstarAgreement": plan_agreement(rows),
    }


def plan_agreement(rows):
    pairs = [
        (scenario["algorithms"]["dijkstra"]["route"], scenario["algorithms"]["astar"]["route"])
        for _, scenario in rows
    ]
    pairs = [(baseline, astar) for baseline, astar in pairs if baseline is not None and astar is not None]
    return {
        "comparableScenarios": len(pairs),
        "sameTotalSeconds": sum(baseline["totalSeconds"] == astar["totalSeconds"] for baseline, astar in pairs),
        "sameRoadNodes": sum(baseline["nodes"] == astar["nodes"] for baseline, astar in pairs),
        "sameChargingStopCount": sum(len(baseline["stops"]) == len(astar["stops"]) for baseline, astar in pairs),
        "sameChargingStations": sum(
            [stop["stationId"] for stop in baseline["stops"]] == [stop["stationId"] for stop in astar["stops"]]
            for baseline, astar in pairs
        ),
        "sameChargingPlan": sum(
            [(stop["stationId"], stop["energyKwh"]) for stop in baseline["stops"]]
            == [(stop["stationId"], stop["energyKwh"]) for stop in astar["stops"]]
            for baseline, astar in pairs
        ),
    }


def summarize(cases):
    rows = [(case, scenario) for case in cases for scenario in case["scenarios"]]
    zero_wait = [(case, scenario) for case, scenario in rows if scenario["seed"] is None]
    seeded_wait = [(case, scenario) for case, scenario in rows if scenario["seed"] is not None]
    return {
        "tripCount": len({(case["originName"], case["destinationName"]) for case in cases}),
        "networkTripCount": len({(case["dataset"], case["networkId"], case["tripId"]) for case in cases}),
        "tripSocCount": len(cases),
        **summarize_scenarios(rows),
        "zeroWait": summarize_scenarios(zero_wait),
        "seededWait": summarize_scenarios(seeded_wait),
    }


def summarize_groups(cases, key):
    groups = defaultdict(list)
    for case in cases:
        groups[case[key]].append(case)
    return {label: summarize(group) for label, group in groups.items()}


def summarize_seeds(cases):
    return [
        {
            "seed": seed,
            **summarize_scenarios([(case, case["scenarios"][index]) for case in cases]),
        }
        for index, seed in enumerate((None, *SEEDS))
    ]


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

    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = {pool.submit(compare_case, *task): index for index, task in enumerate(matrix)}
        for finished in as_completed(jobs):
            results[jobs[finished]] = finished.result()
            if len(results) % 10 == 0 or len(results) == len(matrix):
                print(f"{len(results)}/{len(matrix)} trip and SOC settings evaluated", flush=True)
    cases = [results[index] for index in range(len(matrix))]

    output = {
        "settings": {
            "vehicle": VEHICLE.name,
            "batteryKwh": VEHICLE.battery_kwh,
            "efficiencyKmPerKwh": 1 / (1_000 * VEHICLE.energy_per_m),
            "powerLimitKw": VEHICLE.power_limit_kw,
            "arrivalReservePercent": ARRIVAL_RESERVE_PERCENT,
            "socStepPercent": 1,
            "roundLegConsumptionUp": True,
            "maxStops": None,
            "scenarios": [None, *SEEDS],
            "algorithms": ALGORITHMS,
            "exactAlgorithmsObjective": ["totalSeconds", "chargingStops"],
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

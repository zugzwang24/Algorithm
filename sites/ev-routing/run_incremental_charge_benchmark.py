"""Validate and time the two exact A* implementations on the same multi-stop cases."""

from __future__ import annotations

import argparse
import json
import platform
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import partial
from pathlib import Path
from random import Random
from statistics import median, quantiles
from time import perf_counter_ns

from multi_stop_optimizer import (
    ARRIVAL_RESERVE_PERCENT, KWH_PER_PERCENT, _read_graph, _time_costs, optimize, optimize_incremental,
)
from route_engine import SEEDS
from run_multi_stop_benchmark import benchmark_inputs, compact_route


EXPERIMENTS = Path(__file__).resolve().parent / "experiments"
NETWORKS = (EXPERIMENTS / "multistop-existing-networks.json", EXPERIMENTS / "multistop-regional-network.json")
BENCHMARK_SEEDS = (None, *SEEDS)
SOLVERS = {"astar": partial(optimize, algorithm="astar"), "incrementalAstar": optimize_incremental}


def itinerary_objective(result, problem, stations, legs, ticks):
    if not result["available"]:
        if result.get("steps"):
            raise ValueError("An unavailable result contains an itinerary")
        return None

    scale, drive_ticks, wait_ticks, charge_ticks = ticks
    node, soc = problem["origin"], problem["initialSocPercent"]
    drive = wait = charge_time = visits = 0
    distance = 0.0
    for step in result["steps"]:
        if step["from"] != node or step["startSocPercent"] != soc or node == problem["destination"]:
            raise ValueError("The itinerary breaks its location or SOC chain")
        target, seconds, km = step["to"], step["driveSeconds"], step["distanceKm"]
        road = next((leg for leg in legs[node] if (leg.target, leg.drive_seconds, leg.distance_km) == (target, seconds, km)), None)
        departure = step["departureSocPercent"]
        if road is None or not soc <= departure <= 100 or departure - road.used_percent < 0:
            raise ValueError("The itinerary contains an invalid road leg or battery level")
        gained = departure - soc
        charge = step["charge"]
        if gained:
            station = stations.get(node)
            if station is None or charge is None:
                raise ValueError("The itinerary charges where no charger is recorded")
            step_charge = charge_ticks[station.power_kw] * gained
            if (charge["stationId"], charge["waitSeconds"], charge["effectivePowerKw"],
                    charge["energyKwh"], charge["chargeSeconds"]) != (
                    station.station_id, station.wait_seconds, station.power_kw,
                    round(KWH_PER_PERCENT * gained, 3), round(step_charge / scale, 2)):
                raise ValueError("The reconstructed charging session disagrees with the model")
            visits += 1
            wait += wait_ticks[station.wait_seconds]
            charge_time += step_charge
        elif charge is not None:
            raise ValueError("A visit was charged for zero added energy")
        drive += drive_ticks[seconds]
        distance += km
        node, soc = target, departure - road.used_percent
        if step["arrivalSocPercent"] != soc:
            raise ValueError("The reconstructed arrival SOC disagrees with the road leg")

    elapsed = drive + wait + charge_time
    if node != problem["destination"] or soc < ARRIVAL_RESERVE_PERCENT or soc != result["arrivalSocPercent"]:
        raise ValueError("The itinerary misses the destination or minimum arrival SOC")
    if visits != result["chargingStops"] or round(distance, 3) != result["totalDistanceKm"]:
        raise ValueError("The itinerary disagrees with the total distance or charging count")
    for key, value in (("totalSeconds", elapsed), ("driveSeconds", drive), ("waitSeconds", wait), ("chargeSeconds", charge_time)):
        if result[key] != round(value / scale, 2):
            raise ValueError(f"The itinerary disagrees with {key}")
    return elapsed, visits


def validate_case(case, problem):
    rows = []
    for seed in BENCHMARK_SEEDS:
        stations, legs = _read_graph(problem, seed)
        ticks = _time_costs(stations, legs)
        plans = {"dijkstra": optimize(problem, algorithm="dijkstra", seed=seed)}
        plans.update((name, solve(problem, seed=seed)) for name, solve in SOLVERS.items())
        label = f"{case['tripId']} at {case['socPercent']}% / seed {seed}"
        try:
            objectives = {name: itinerary_objective(plan, problem, stations, legs, ticks) for name, plan in plans.items()}
        except ValueError as error:
            raise ValueError(f"{label}: {error}") from error
        reference = objectives["dijkstra"]
        if any(objective != reference for objective in objectives.values()):
            raise ValueError(f"Different optimum on {label}: {objectives}")
        rows.append({
            **case, "seed": seed, "exactTimeTicks": str(reference[0]) if reference else None,
            "ticksPerSecond": str(ticks[0]), "chargingStops": reference[1] if reference else None,
            "algorithms": {name: {"expandedStates": plan["expandedStates"], "route": compact_route(plan)}
                           for name, plan in plans.items()},
        })
    return rows


def measure(scenarios, repeats):
    order = list(SOLVERS)
    rng = Random(20261130)
    rng.shuffle(scenarios)
    for index, (row, problem) in enumerate(scenarios, 1):
        seed = row["seed"]
        for solve in SOLVERS.values():
            solve(problem, seed=seed)
        times = {name: [] for name in SOLVERS}
        first = rng.randrange(2)
        for repeat in range(repeats):
            for name in order if (first + repeat) % 2 == 0 else order[::-1]:
                solve = SOLVERS[name]
                start = perf_counter_ns()
                plan = solve(problem, seed=seed)
                times[name].append(perf_counter_ns() - start)
                known = row["algorithms"][name]
                if plan["expandedStates"] != known["expandedStates"] or compact_route(plan) != known["route"]:
                    raise ValueError(f"Unstable result for {name} in {row['tripId']} / seed {seed}")
                del plan
        for name, samples in times.items():
            row["algorithms"][name]["wallNs"] = samples
        if index % 200 == 0 or index == len(scenarios):
            print(f"Timed {index}/{len(scenarios)} scenarios", flush=True)


def summary(rows):
    if not rows:
        return None
    runtimes = {name: [median(row["algorithms"][name]["wallNs"]) for row in rows] for name in SOLVERS}
    baseline, incremental = (runtimes[name] for name in SOLVERS)
    return {
        "scenarios": len(rows),
        "feasible": sum(row["exactTimeTicks"] is not None for row in rows),
        "sameRestoredItineraryAsAstar": sum(row["algorithms"]["astar"]["route"] == row["algorithms"]["incrementalAstar"]["route"] for row in rows),
        "incrementalFasterScenarios": sum(b < a for a, b in zip(baseline, incremental)),
        "medianPairedSpeedup": median(a / b for a, b in zip(baseline, incremental)),
        "algorithms": {
            name: {
                "p50Ms": median(values) / 1e6,
                "p95Ms": (quantiles(values, n=20, method="inclusive")[18] if len(values) > 1 else values[0]) / 1e6,
                "expandedStates": sum(row["algorithms"][name]["expandedStates"] for row in rows),
                "totalTimedSeconds": sum(sum(row["algorithms"][name]["wallNs"]) for row in rows) / 1e9,
            } for name, values in runtimes.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("networks", type=Path, nargs="*", default=NETWORKS)
    parser.add_argument("--output", type=Path, default=EXPERIMENTS / "incremental-charge-comparison.json")
    parser.add_argument("--workers", type=int, default=5, help="Parallel workers for untimed correctness validation")
    parser.add_argument("--repeats", type=int, default=6)
    args = parser.parse_args()
    if args.workers < 1 or args.repeats < 2 or args.repeats % 2:
        parser.error("workers must be positive and repeats must be positive, even, and at least two")
    tasks = list(benchmark_inputs(args.networks))
    if not tasks:
        parser.error("no benchmark conditions were supplied")

    verified = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        pending = {pool.submit(validate_case, case, problem): index for index, (case, problem) in enumerate(tasks)}
        for future in as_completed(pending):
            verified[pending[future]] = future.result()
            if len(verified) % 10 == 0 or len(verified) == len(tasks):
                print(f"Validated {len(verified)}/{len(tasks)} trip and SOC conditions", flush=True)

    cases = [row for index in range(len(tasks)) for row in verified[index]]
    scenarios = [(row, problem) for index, (_, problem) in enumerate(tasks) for row in verified[index]]
    # The correctness workers have exited. Only one process runs timed solver calls.
    measure(scenarios, args.repeats)

    stops = {
        "zero": [row for row in cases if row["chargingStops"] == 0],
        "one": [row for row in cases if row["chargingStops"] == 1],
        "multiple": [row for row in cases if row["chargingStops"] is not None and row["chargingStops"] > 1],
    }
    output = {
        "settings": {"networks": [path.name for path in args.networks], "seeds": BENCHMARK_SEEDS,
                     "maxStops": None, "timedRepeats": args.repeats, "python": platform.python_version(),
                     "platform": platform.platform(), "processor": platform.processor(),
                     "timingIncludes": ["graph and tick setup", "A* heuristic setup", "search", "itinerary reconstruction"]},
        "summary": {"overall": summary(cases), "byChargingStops": {key: summary(rows) for key, rows in stops.items()},
                    "byNetworkFile": {name: summary([row for row in cases if row["dataset"] == name])
                                      for name in sorted({row["dataset"] for row in cases})}},
        "cases": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    temporary.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(args.output)
    print(args.output)


if __name__ == "__main__":
    main()

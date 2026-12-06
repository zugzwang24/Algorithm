"""Recheck the original multi-charge cohort and new OSM landmark graphs under battery uncertainty."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import tracemalloc
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from functools import partial
from pathlib import Path
from random import Random
from statistics import median
from time import perf_counter_ns, process_time_ns

from multi_stop_optimizer import VEHICLE, optimize, optimize_incremental
from route_engine import SEEDS, wait_seconds
from run_multi_stop_benchmark import benchmark_inputs

HERE = Path(__file__).resolve().parent
EXP = HERE / "experiments"
CHARGERS = HERE.parents[1] / "data/ev/processed/kepco-chargers-with-coordinates.csv"
WAIT_SETTINGS = (None, *SEEDS)
MODELS = {
    "original": {"chargeArrivalReservePercent": 0, "chargingCurve": "constant", "socStepPercent": 1},
    "reserve": {"chargeArrivalReservePercent": 5, "chargingCurve": "constant", "socStepPercent": 1},
    "taper": {"chargeArrivalReservePercent": 0, "chargingCurve": "taper-sensitivity", "socStepPercent": 1},
    "reserveTaper": {"chargeArrivalReservePercent": 5, "chargingCurve": "taper-sensitivity", "socStepPercent": 1},
    "fineGrid": {"chargeArrivalReservePercent": 5, "chargingCurve": "taper-sensitivity", "socStepPercent": 0.5},
}
SOLVERS = {"dijkstra": optimize, "astar": partial(optimize, algorithm="astar"), "incremental": optimize_incremental}


def published_powers():
    powers = defaultdict(set)
    with CHARGERS.open(encoding="utf-8-sig", newline="") as src:
        for row in csv.DictReader(src):
            if row["rated_power_kw"]:
                p = float(row["rated_power_kw"])
                if p > 0:
                    powers[row["station_id"]].add(p)
    return powers


def select_power(problem, powers):
    stations = {}
    for k, st in problem["stations"].items():
        available = powers[st["stationId"]]
        if not available:
            raise ValueError(f"Missing recorded charger rating for {st['stationId']}")
        stations[k] = {**st, "powerKw": min(available)}
    return {**problem, "stations": stations}


def tasks_for(suite, graph):
    # Membership is fixed using the original flat-power matched cases, before applying the changes.
    members = set()
    if suite == "original":
        archived = json.loads((EXP / "incremental-charge-comparison.json").read_text(encoding="utf-8"))
        members = {(r["tripId"], r["seed"]) for r in archived["cases"] if (r["chargingStops"] or 0) >= 2}
    powers = published_powers()
    for case, problem in benchmark_inputs([graph]):
        configurations = [("source", name) for name in ("original", "reserve", "taper", "reserveTaper")]
        if suite == "landmarks":
            configurations.extend([("source", "fineGrid"), ("lowestListed", "reserveTaper")])
        elif suite == "regional-stress":
            configurations = [("lowestListed", "reserveTaper")]
        for power_mode, name in configurations:
            graph_problem = select_power(problem, powers) if power_mode == "lowestListed" else problem
            prepared = {**graph_problem, "batteryModel": MODELS[name]}
            for seed in WAIT_SETTINGS:
                if suite == "original" and (case["tripId"], seed) not in members:
                    continue
                yield {**case, "powerScenario": power_mode, "model": name, "seed": seed}, prepared


def validate_plan(problem, seed, result):
    """Independent replay uses the input JSON and rational elapsed time, without solver tables."""
    if not result["available"]:
        if result.get("steps"):
            raise AssertionError("An infeasible result returned steps")
        return None
    model = problem["batteryModel"]
    grid = Fraction(str(model["socStepPercent"]))
    cap = Fraction(str(VEHICLE.battery_kwh))
    km_per_kwh = Fraction(str(1 / (1_000 * VEHICLE.energy_per_m)))
    node = problem["origin"]
    soc = Fraction(str(problem["initialSocPercent"]))
    elapsed = Fraction(0)
    visits = 0
    stop_log = []
    for i, step in enumerate(result["steps"]):
        if step["from"] != node or Fraction(str(step["startSocPercent"])) != soc:
            raise AssertionError("Disconnected reconstructed states")
        departure = Fraction(str(step["departureSocPercent"]))
        if not soc <= departure <= 100 or (departure - soc) % grid != 0:
            raise AssertionError("Invalid departure charge")
        if departure > soc:
            station = problem["stations"][node]
            if i > 0 and soc < model["chargeArrivalReservePercent"]:
                raise AssertionError("Charging began below the intermediate reserve")
            wait = wait_seconds(seed, station["stationId"]) if seed is not None else station.get("waitSeconds", 0)
            bands = [(100, 37)] if model["chargingCurve"] == "constant" else [(80, 37), (90, 25), (100, 15)]
            charge_seconds = Fraction(0)
            start = 0
            for upper, band_kw in bands:
                width = max(0, min(upper, departure) - max(start, soc))
                power = min(Fraction(str(station["powerKw"])), band_kw)
                charge_seconds += width * cap * 36 / power
                start = upper
            charge = step["charge"]
            if (charge["stationId"] != station["stationId"] or charge["waitSeconds"] != wait
                    or Fraction(str(charge["energyKwh"])) != (departure - soc) * cap / 100
                    or charge["chargeSeconds"] != round(float(charge_seconds), 2)):
                raise AssertionError("Invalid reconstructed charge")
            stop_log.append([station["stationId"], float(soc), float(departure), station["powerKw"]])
            visits += 1
            elapsed += Fraction(str(wait)) + charge_seconds
        elif step["charge"] is not None:
            raise AssertionError("Spurious charge event")
        matched = any(r["from"] == node and r["to"] == step["to"] and r["distanceKm"] == step["distanceKm"]
                      and r["driveSeconds"] == step["driveSeconds"] for r in problem["legs"])
        if not matched:
            raise AssertionError("Unrecorded road leg")
        raw_kwh = Fraction(str(step["distanceKm"])) / km_per_kwh
        used = math.ceil(raw_kwh / (cap * grid / 100)) * grid
        soc = departure - used
        if soc < 0 or soc != Fraction(str(step["arrivalSocPercent"])):
            raise AssertionError("Invalid reconstructed arrival charge")
        elapsed += Fraction(str(float(step["driveSeconds"])))
        node = step["to"]
    reported = Fraction(int(result["totalTimeTicks"]), int(result["ticksPerSecond"]))
    if (node != problem["destination"] or soc < 5 or visits != result["chargingStops"] or elapsed != reported):
        raise AssertionError("Exact elapsed time, reserve or stop count mismatch")
    return {"time": str(elapsed), "seconds": result["totalSeconds"], "stops": stop_log,
            "nodes": [problem["origin"], *(step["to"] for step in result["steps"])]}


def check(task):
    case, p = task
    seed = case["seed"]
    plans = {}
    for name, solver in SOLVERS.items():
        result = solver(p, seed=seed)
        plan = validate_plan(p, seed, result)
        plans[name] = {"plan": plan, "candidates": result["generatedCandidates"],
                       "expanded": result["expandedStates"], "pushes": result["queuePushes"]}
    objectives = {(p["plan"]["time"], len(p["plan"]["stops"])) if p["plan"] else None for p in plans.values()}
    if len(objectives) != 1:
        raise AssertionError((case, objectives))
    ref = plans["dijkstra"].pop("plan")
    if ref is not None:
        plans["dijkstra"]["seconds"] = ref["seconds"]
        plans["dijkstra"]["count"] = len(ref["stops"])
    sample = {k: v for k, v in case.items() if k not in ("dataset", "category")}
    return {**sample, "available": ref is not None, "algorithms": plans}


def time_queries(jobs, cases, repeats):
    # Independent processes used for correctness have exited before timed queries.
    order = list(range(len(jobs)))
    Random(9331).shuffle(order)
    for index in order:
        case, problem = jobs[index]
        if case["powerScenario"] != "source" or case["model"] != "reserveTaper":
            continue
        solvers = ("astar", "incremental")
        for name in solvers:
            cases[index]["algorithms"][name]["wallNs"] = []
            SOLVERS[name](problem, seed=case["seed"])
        for iteration in range(repeats):
            for name in solvers if (index + iteration) % 2 == 0 else solvers[::-1]:
                start = perf_counter_ns()
                result = SOLVERS[name](problem, seed=case["seed"])
                wall = perf_counter_ns() - start
                record = cases[index]["algorithms"][name]
                plan = record["plan"]
                objective = Fraction(int(result["totalTimeTicks"]), int(result["ticksPerSecond"])) if result["available"] else None
                expected = Fraction(plan["time"]) if plan else None
                if (objective != expected or result["generatedCandidates"] != record["candidates"]
                        or result["expandedStates"] != record["expanded"]
                        or (plan and result["chargingStops"] != len(plan["stops"]))):
                    raise AssertionError("Measured search differs from the validated run")
                record["wallNs"].append(wall)


def cpu_samples(jobs, cases, repeats):
    # Windows process CPU accounting can be quantized over individual millisecond calls.
    # Use serial batches of at least ~100ms per solver for one multi-charge case per network.
    selected = {}
    for index, (case, _) in enumerate(jobs):
        if case["seed"] != 4 or case["model"] != "reserveTaper" or case["powerScenario"] != "source":
            continue
        record = cases[index]["algorithms"]["astar"]["plan"]
        if record and len(record["stops"]) >= 2:
            selected.setdefault(case["networkId"], index)
    results = []
    for idx in selected.values():
        case, p = jobs[idx]
        names = ("astar", "incremental")
        measures = {}
        for name in names:
            reference = median(cases[idx]["algorithms"][name]["wallNs"])
            measures[name] = {"runsPerBatch": max(1, math.ceil(100_000_000 / reference)),
                              "processNsPerQuery": []}
        for repeat in range(repeats):
            for name in names if repeat % 2 == 0 else names[::-1]:
                runs = measures[name]["runsPerBatch"]
                start = process_time_ns()
                for _ in range(runs):
                    SOLVERS[name](p, seed=case["seed"])
                measures[name]["processNsPerQuery"].append((process_time_ns() - start) / runs)
        # Separate Python allocation pass; tracing must not perturb the wall/CPU samples.
        for name in names:
            tracemalloc.start()
            try:
                SOLVERS[name](p, seed=case["seed"])
                measures[name]["peakTracedPythonKiB"] = tracemalloc.get_traced_memory()[1] / 1024
            finally:
                tracemalloc.stop()
        results.append({"networkId": case["networkId"], "tripId": case["tripId"], "socPercent": case["socPercent"],
                        "seed": case["seed"], "algorithms": measures})
    return results


def summary(cases):
    valid = [r for r in cases if r["available"]]
    multi = [r for r in valid if len(r["algorithms"]["astar"]["plan"]["stops"]) >= 2]
    out = {"scenarios": len(cases), "feasible": len(valid), "multiple": len(multi),
           "exactAgreement": len(cases),
           "fullPlanAgreement": sum(r["algorithms"]["astar"]["plan"] == r["algorithms"]["incremental"]["plan"] for r in valid)}
    for name in ("astar", "incremental"):
        data = [r["algorithms"][name] for r in valid]
        stops = [a["plan"]["stops"] for a in data]
        out[name] = {
            "withZeroArrival": sum(any(s[1] == 0 for s in visit) for visit in stops),
            "withFullDeparture": sum(any(s[2] == 100 for s in visit) for visit in stops),
            "withSlowCharge": sum(any(s[3] < 37 for s in visit) for visit in stops),
            "totalSecondsMedian": median(a["plan"]["seconds"] for a in data) if data else None,
            "generatedCandidates": sum(a["candidates"] for a in data),
            "expandedStates": sum(a["expanded"] for a in data),
        }
    timed = [r for r in cases if "wallNs" in r["algorithms"]["astar"]]
    if timed:
        out["timing"] = {}
        for group, rows in (("all", timed), ("multi", [r for r in multi if "wallNs" in r["algorithms"]["astar"]])):
            if not rows:
                continue
            base, inc = ([median(r["algorithms"][a]["wallNs"])/1e6 for r in rows] for a in ("astar", "incremental"))
            out["timing"][group] = {"n": len(rows), "astarMedianMs": median(base), "incrementalMedianMs": median(inc),
                                     "incrementalFaster": sum(i < b for b,i in zip(base,inc)),
                                     "medianPairedSpeedup": median(b/i for b,i in zip(base,inc))}
    return out


def add_matched_summaries(result):
    """Summarize matched route changes independently from cross-sectional medians."""
    cases = result["cases"]
    keyed = defaultdict(dict)
    for row in cases:
        key = row["networkId"], row["tripId"], row["socPercent"], row["seed"]
        keyed[(row["powerScenario"], row["model"])][key] = row
    paired = {}
    for label, left, right in (
        ("reserveVsOriginal", ("source", "original"), ("source", "reserve")),
        ("taperVsOriginal", ("source", "original"), ("source", "taper")),
        ("combinedVsOriginal", ("source", "original"), ("source", "reserveTaper")),
        ("halfPointVsWholePoint", ("source", "reserveTaper"), ("source", "fineGrid")),
        ("lowestListedVsSource", ("source", "reserveTaper"), ("lowestListed", "reserveTaper")),
    ):
        if left not in keyed or right not in keyed:
            continue
        a,b = keyed[left],keyed[right]
        if a.keys()!=b.keys():
            raise ValueError("Paired designs must have identical scenario keys")
        deltas = []
        changed_stops = 0
        changed_count = 0
        for key,r in a.items():
            plans = (v["algorithms"]["incremental"]["plan"] for v in (r,b[key]))
            first,second = plans
            if first is None or second is None:
                continue
            deltas.append(float(Fraction(second["time"]) - Fraction(first["time"])))
            changed_stops += [s[0] for s in first["stops"]] != [s[0] for s in second["stops"]]
            changed_count += len(first["stops"]) != len(second["stops"])
        paired[label] = {"commonScenarios":len(a),"bothFeasible":len(deltas),
                         "differentArrivalTimes":sum(x != 0 for x in deltas),
                         "medianDeltaSeconds":median(deltas) if deltas else None,
                         "largestAbsoluteDeltaSeconds":max(map(abs,deltas),default=None),
                         "changedStationSequence":changed_stops,"changedStopCount":changed_count}
    result["matchedComparisons"] = paired
    target = [r for r in cases if r["model"] == "reserveTaper" and r["powerScenario"] == "source"]
    result["combinedModelByNetwork"] = {name:summary([r for r in target if r["networkId"]==name])
                                        for name in sorted({r["networkId"] for r in target})}
    result["combinedModelByInitialSoc"] = {str(soc):summary([r for r in target if r["socPercent"]==soc])
                                          for soc in sorted({r["socPercent"] for r in target})}


def save_result(result, output):
    add_matched_summaries(result)
    tmp = output.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("original","regional-stress","landmarks"), required=True)
    parser.add_argument("--graph", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--retime-from", type=Path, help="Reuse verified landmark cases and write a separate timing replicate")
    parser.add_argument("--repeats", type=int, default=6)
    args = parser.parse_args()
    if args.repeats < 2 or args.repeats % 2 or args.workers < 1:
        parser.error("Use a positive worker count and an even repeat count of at least two.")
    graph = args.graph or EXP / ("multistop-landmark-networks.json" if args.suite == "landmarks" else "multistop-regional-network.json")
    suffix = "-replicate" if args.retime_from else ""
    output = args.output or EXP / f"battery-sensitivity-{args.suite}{suffix}.json"
    jobs = list(tasks_for(args.suite, graph))
    if not jobs:
        raise ValueError("No cases selected")
    earlier_runs = []
    if args.retime_from:
        if args.suite != "landmarks":
            parser.error("--retime-from applies to the timed landmarks suite")
        if args.retime_from.resolve() == output.resolve():
            parser.error("Write the timing replicate to a distinct output file")
        previous = json.loads(args.retime_from.read_text(encoding="utf-8"))
        if previous["settings"].get("networkSha256") != hashlib.sha256(graph.read_bytes()).hexdigest():
            raise ValueError("Network differs from the previously validated file")
        earlier_runs = list(previous.get("previousTimingSummaries", []))
        earlier_runs.append({"batch": len(earlier_runs) + 1,
                             "timing": previous["summary"]["reserveTaper/source"]["timing"],
                             "cpuBatchSamples": previous.get("cpuBatchSamples", [])})
        cases = previous["cases"]
        if (len(jobs) != len(cases) or any(any(row[k] != value for k, value in spec.items()
                if k not in ("dataset", "category")) for (spec, _), row in zip(jobs, cases))):
            raise ValueError("Scenario keys differ from the validated file")
    else:
        with ProcessPoolExecutor(args.workers) as pool:
            cases = []
            for row in pool.map(check, jobs, chunksize=4):
                cases.append(row)
                if len(cases) % 165 == 0:
                    print("Validated", len(cases), "of", len(jobs), flush=True)
    cpu = []
    if args.suite == "landmarks":
        print("Correctness complete; beginning serial paired timings", flush=True)
        time_queries(jobs, cases, args.repeats)
        cpu = cpu_samples(jobs, cases, args.repeats)
    groups = defaultdict(list)
    for row in cases:
        groups[row["model"] + "/" + row["powerScenario"]].append(row)
    result = {"settings": {"graph": graph.name, "suite": args.suite, "models": MODELS,
               "powerModes": {"source": "recorded graph rating", "lowestListed": "hypothesis: only the lowest-rated listed connector is available at each site"},
               "seeds": WAIT_SETTINGS, "python": platform.python_version(), "platform": platform.platform(), "networkSha256": hashlib.sha256(graph.read_bytes()).hexdigest(),
               "stateRepresentation": "Tuple-backed immutable keys in all three searches",
               "cpu": platform.processor(), "timedRepeats": args.repeats if args.suite == "landmarks" else 0,
               "timer": "perf_counter_ns; serial warm paired alternating calls from prepared road legs through itinerary reconstruction"},
              "summary": {k: summary(rows) for k,rows in groups.items()}, "cpuBatchSamples": cpu, "previousTimingSummaries": earlier_runs, "cases": cases}
    save_result(result, output)
    print(json.dumps(result["summary"], indent=2), flush=True)


if __name__ == "__main__":
    main()

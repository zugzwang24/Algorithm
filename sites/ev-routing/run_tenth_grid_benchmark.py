"""Pair the 1, 0.5 and 0.1 percentage-point grids on the archived 396 landmark cases."""

import hashlib
import json
import platform
from fractions import Fraction
from itertools import combinations
from random import Random
from statistics import mean, median
from time import perf_counter_ns

from multi_stop_optimizer import optimize_incremental
from run_battery_sensitivity import EXP, MODELS, WAIT_SETTINGS, validate_plan
from run_multi_stop_benchmark import benchmark_inputs


STEPS = (1, 0.5, 0.1)
REPEATS = 3
GRAPH = EXP / "multistop-landmark-networks.json"
ARCHIVE = EXP / "battery-sensitivity-landmarks.json"
OUTPUT = EXP / "landmark-tenth-grid-comparison.json"


def key(row):
    return tuple(row[k] for k in ("networkId", "tripId", "socPercent", "seed"))


def objective(result):
    if not result["available"]:
        return None
    return (Fraction(int(result["totalTimeTicks"]), int(result["ticksPerSecond"])), result["chargingStops"])


def summarize(rows, coarse, fine):
    a, b = str(coarse), str(fine)
    diff = [Fraction(row["grids"][a]["time"]) - Fraction(row["grids"][b]["time"]) for row in rows]
    index = max(range(len(rows)), key=diff.__getitem__)
    return {
        "faster": sum(x > 0 for x in diff), "equal": diff.count(0), "slower": sum(x < 0 for x in diff),
        "meanSavingSeconds": float(mean(diff)), "medianSavingSeconds": float(median(diff)),
        "maxSavingSeconds": float(diff[index]), "maxCase": key(rows[index]), "maxCaseTies": diff.count(diff[index]),
    }


def main():
    archive = json.loads(ARCHIVE.read_text(encoding="utf-8"))
    fingerprint = hashlib.sha256(GRAPH.read_bytes()).hexdigest()
    assert archive["settings"]["networkSha256"] == fingerprint
    archived = {}
    for row in archive["cases"]:
        if row["powerScenario"] == "source" and row["model"] in ("reserveTaper", "fineGrid"):
            name = 1 if row["model"] == "reserveTaper" else 0.5
            p = row["algorithms"]["incremental"]["plan"]
            archived[key(row), name] = (Fraction(p["time"]), len(p["stops"]))
    jobs = [({**case, "seed": seed}, problem) for case, problem in benchmark_inputs([GRAPH])
            for seed in WAIT_SETTINGS]
    assert len(archived) == 792 and len(jobs) == len({key(c) for c, _ in jobs}) == 396
    rng = Random(307)
    rng.shuffle(jobs)
    rows = []
    for index, (case, problem) in enumerate(jobs):
        sequence = list(STEPS)
        rng.shuffle(sequence)
        grid_data, objectives, inputs = {}, {}, {}
        for step in sequence:
            p = {**problem, "batteryModel": {**MODELS["reserveTaper"], "socStepPercent": step}}
            inputs[step] = p
            r = optimize_incremental(p, seed=case["seed"])  # warm run, also replayed outside timing
            plan = validate_plan(p, case["seed"], r)
            objectives[step] = objective(r)
            assert plan is not None, (case, step)
            if step in (1, 0.5):
                assert archived[key(case), step] == objectives[step], (case, step)
            grid_data[str(step)] = {**plan, "wallMs": [], "expanded": r["expandedStates"],
                                    "candidates": r["generatedCandidates"]}
        # Rotate the three grid sizes so each has each timing position once per case.
        for i in range(REPEATS):
            for step in sequence[i:] + sequence[:i]:
                start = perf_counter_ns()
                r = optimize_incremental(inputs[step], seed=case["seed"])
                wall = (perf_counter_ns() - start) / 1e6
                assert objective(r) == objectives[step] and r["expandedStates"] == grid_data[str(step)]["expanded"]
                grid_data[str(step)]["wallMs"].append(wall)
        labels = ("networkId", "tripId", "originName", "destinationName", "socPercent", "seed")
        rows.append({k: case[k] for k in labels} | {"grids": grid_data})
        if (index + 1) % 50 == 0:
            print(f"{index + 1}/{len(jobs)} paired scenarios", flush=True)
    rows.sort(key=lambda r: (*key(r)[:3], r["seed"] or 0))
    result = {"settings": {"graph": GRAPH.name, "networkSha256": fingerprint, "solver": "incremental A*",
                           "baseModel": MODELS["reserveTaper"], "gridStepPercent": STEPS, "waitSeeds": WAIT_SETTINGS,
                           "sourcePower": True, "warmups": 1, "timedRepeats": REPEATS, "timing": "serial rotated-order wall time from prepared input to restored plan, excluding replay",
                           "python": platform.python_version(), "cpu": platform.processor()},
              "summary": {"cases": len(rows), "feasibleAtAllGrids": len(rows),
                          "medianQueryMs": {str(s): median(median(r["grids"][str(s)]["wallMs"]) for r in rows) for s in STEPS},
                          "matchedChanges": {f"{a}_to_{b}": summarize(rows, a, b) for a, b in combinations(STEPS, 2)}},
              "cases": rows}
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()

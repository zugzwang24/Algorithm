"""Compare identical landmark queries with fastest-only or time/energy road alternatives."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean, median

from multi_stop_optimizer import optimize_incremental
from run_multi_stop_benchmark import benchmark_inputs, compact_route

EXPERIMENTS = Path(__file__).resolve().parent / "experiments"


def comparison(network_path):
    rows = []
    for case, problem in benchmark_inputs([network_path]):
        fastest = {}
        for leg in problem["legs"]:
            pair = leg["from"], leg["to"]
            previous = fastest.get(pair)
            if previous is None or (leg["driveSeconds"], leg["distanceKm"]) < (
                previous["driveSeconds"],
                previous["distanceKm"],
            ):
                fastest[pair] = leg
        baseline = {**problem, "legs": list(fastest.values())}
        for seed in (None, *range(1, 11)):
            before = compact_route(optimize_incremental(baseline, seed=seed))
            after = compact_route(optimize_incremental(problem, seed=seed))
            if before and (not after or after["totalSeconds"] > before["totalSeconds"] + 0.011):
                raise ValueError("More road alternatives worsened an exact minimum-time plan")

            def compact(plan):
                if not plan:
                    return None
                return {k: plan[k] for k in ("totalSeconds", "totalDistanceKm", "nodes", "stops")}

            gap = round(before["totalSeconds"] - after["totalSeconds"], 2) if before and after else None
            rows.append(
                {
                    **case,
                    "seed": seed,
                    "fastestOnly": compact(before),
                    "roadAlternatives": compact(after),
                    "secondsSaved": gap,
                }
            )

    def summary(group):
        gaps = [row["secondsSaved"] for row in group if row["secondsSaved"] is not None]
        return {
            "conditions": len(group),
            "bothFeasible": len(gaps),
            "bothUnavailable": sum(not r["fastestOnly"] and not r["roadAlternatives"] for r in group),
            "newlyFeasible": sum(not r["fastestOnly"] and bool(r["roadAlternatives"]) for r in group),
            "strictlyEarlier": sum(g > 0 for g in gaps),
            "meanSecondsSavedOnComparable": round(mean(gaps), 2) if gaps else None,
            "medianSecondsSavedOnComparable": median(gaps) if gaps else None,
            "maxSecondsSaved": max(gaps, default=None),
        }

    return {
        "model": {
            "initialChargePercent": [13, 25, 45],
            "destinationReservePercent": 5,
            "powerLimitKw": 37,
            "model": "Fixed power and whole-percent SOC, no intermediate reserve; only the road alternatives vary.",
            "comparison": "For each ordered candidate pair, all feasible prepared time/energy alternatives versus its minimum-time leg.",
        },
        "summary": summary(rows),
        "regions": {
            region: summary([r for r in rows if r["networkId"] == region])
            for region in sorted({r["networkId"] for r in rows})
        },
        "cases": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--networks", type=Path, default=EXPERIMENTS / "multistop-landmark-networks.json")
    parser.add_argument(
        "--output", type=Path, default=EXPERIMENTS / "landmark-road-alternatives-comparison.json"
    )
    args = parser.parse_args()
    results = comparison(args.networks)
    print(json.dumps(results["summary"], ensure_ascii=False))
    tmp = args.output.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(results, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    tmp.replace(args.output)

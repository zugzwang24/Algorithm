"""Compare feasible one-stop charging sites on directed landmark road alternatives."""

import json
from pathlib import Path
from statistics import mean

from multi_stop_optimizer import ARRIVAL_RESERVE_PERCENT, BatteryModel, _charge_prefixes, _read_graph, _time_costs
from route_engine import SEEDS
from run_multi_stop_benchmark import benchmark_inputs


EXPERIMENTS = Path(__file__).resolve().parent / "experiments"
MODEL = BatteryModel(charge_arrival_reserve_percent=5, charging_curve="taper-sensitivity")


def compare(problem, seed):
    stations, roads = _read_graph(problem, seed, MODEL)
    scale, drives, waits, charge = _time_costs(stations, roads, MODEL)
    prefixes = _charge_prefixes(stations, charge, MODEL)
    soc, origin, goal = problem["initialSocPercent"], problem["origin"], problem["destination"]
    # The policies only compete on trips that need a stop and can finish with one.
    if any(leg.target == goal and soc - leg.used_percent >= ARRIVAL_RESERVE_PERCENT for leg in roads[origin]):
        return {"outcome": "direct"}
    options = {}
    for first in roads[origin]:
        site = stations.get(first.target)
        arrival = soc - first.used_percent
        if not site or arrival < MODEL.charge_arrival_reserve_percent:
            continue
        prefix = prefixes[site.power_kw]
        for second in roads[first.target]:
            if second.target != goal:
                continue
            departure = second.used_percent + ARRIVAL_RESERVE_PERCENT
            if departure <= arrival:
                return {"outcome": "direct"}   # Drive through this anchor without charging.
            if departure > 100:
                continue
            total = drives[first.drive_seconds] + drives[second.drive_seconds] + waits[site.wait_seconds]
            total += prefix[departure] - prefix[arrival]
            # Rank sites by their closest *feasible* approach. Within each site give both
            # policies its fastest feasible plan, including alternative approaches.
            previous = options.get(first.target)
            if previous is None:
                options[first.target] = (first.distance_km, total)
            else:
                options[first.target] = (min(first.distance_km, previous[0]), min(total, previous[1]))
    if not options:
        return {"outcome": "no_one_stop_route"}
    nearest = min(options, key=lambda site: (options[site][0], options[site][1], site))
    fastest = min(options, key=lambda site: (options[site][1], options[site][0], site))
    gap = options[nearest][1] - options[fastest][1]
    return {"outcome": "charge", "feasibleSites": len(options), "nearest": stations[nearest].name,
            "fastest": stations[fastest].name, "sameTime": gap == 0, "gapSeconds": round(gap / scale, 3)}


def summarize(rows):
    charge = [r for r in rows if r["outcome"] == "charge"]
    choice = [r for r in charge if r["feasibleSites"] > 1]
    def stats(cases):
        return {"count": len(cases), "ties": sum(c["sameTime"] for c in cases),
                "meanGapSeconds": round(mean(c["gapSeconds"] for c in cases), 2) if cases else None}
    return {"all": len(rows), "noOneStopRoute": sum(r["outcome"] == "no_one_stop_route" for r in rows),
            "direct": sum(r["outcome"] == "direct" for r in rows), "charging": stats(charge),
            "twoOrMoreFeasibleSites": stats(choice)}


if __name__ == "__main__":
    rows = [{**case, "seed": seed, **compare(problem, seed)}
            for case, problem in benchmark_inputs([EXPERIMENTS / "multistop-landmark-networks.json"])
            for seed in (None, *SEEDS)]
    result = {"settings": {"chargeArrivalReservePercent": 5, "destinationReservePercent": 5,
                           "chargingCurve": MODEL.charging_curve, "socStepPercent": 1,
                           "maximumStops": 1, "roadChoices": "direct or two retained road legs via a single site"},
              "summary": {"zeroWait": summarize([r for r in rows if r["seed"] is None]),
                          "seeded": summarize([r for r in rows if r["seed"] is not None])}, "cases": rows}
    destination = EXPERIMENTS / "landmark-nearest-comparison.json"
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(destination)
    print(json.dumps(result["summary"], indent=2))

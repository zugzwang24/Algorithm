"""Benchmark Dijkstra and A* on a one-charge model with profile-specific OSM road legs."""

from __future__ import annotations

import argparse
import json
import platform
import sqlite3
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter_ns

import route_engine
from road_profiles import NON_MOTORWAY_TIME_FACTOR, ROAD_PROFILES, TollIndex, load_toll_index
from route_engine import (
    RESERVE, SEEDS, VEHICLE_PROFILES, DrivingLeg, DrivingOption, DrivingPlan, EVRouter, RoadGraph,
    aerial_m, build_candidate_graph, search_candidate_graph, wait_seconds,
)
from run_strategy_experiment import TRIPS, Trip


PROJECT = Path(__file__).resolve().parent
DATA = PROJECT.parents[1] / "data" / "ev"
PROFILES = ROAD_PROFILES
SOC_LEVELS = tuple(range(5, 101, 5))
CAPS = (3, 6, 12)
ALGORITHMS = ("dijkstra", "astar")
VEHICLE = VEHICLE_PROFILES["ray-ev"]
BATTERY = VEHICLE.battery_kwh
INITIAL_RANGE = BATTERY / VEHICLE.energy_per_m
FULL_RANGE = INITIAL_RANGE * (1 - RESERVE)
TOLL_INDEX = None


@dataclass(frozen=True)
class PreparedStation:
    station: dict
    lower_distance_m: float
    approaches: tuple[tuple[DrivingLeg, DrivingLeg | None, DrivingLeg], ...]


def open_worker(toll_index: TollIndex, road_limit: int) -> None:
    global TOLL_INDEX
    TOLL_INDEX = toll_index
    route_engine.MAX_ROUTE_EXPANSIONS = road_limit


def prepare_job(trip: Trip, profile: str, data: Path, road_limit: int) -> dict:
    started = perf_counter_ns()
    router = EVRouter(data)
    with closing(sqlite3.connect(router.graph_path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        graph = RoadGraph(connection, road_profile=profile, toll_index=TOLL_INDEX)
        origin, destination = graph.snap(trip.origin[1:]), graph.snap(trip.destination[1:])
        searches = limit_hits = 0

        def search(start, end, limit, **kwargs):
            nonlocal searches, limit_hits
            graph.remaining = road_limit
            graph.truncated = False
            leg = graph.search(start, end, limit, **kwargs)
            searches += 1
            limit_hits += graph.truncated
            return leg

        preferred = search(origin, destination, FULL_RANGE)
        shortest = search(origin, destination, FULL_RANGE, nearest=True)
        if preferred is None and shortest is None and graph.truncated:
            preferred = search(origin, destination, FULL_RANGE, first_feasible=True)
        direct_legs = tuple(leg for leg in (preferred, shortest) if leg is not None)
        needs_charge = [soc for soc in SOC_LEVELS if not any(
            leg.metres <= INITIAL_RANGE * soc / 100 - INITIAL_RANGE * RESERVE for leg in direct_legs
        )]
        max_approach = INITIAL_RANGE * max(needs_charge, default=0) / 100
        candidates, candidate_bound = router.candidates(origin.point, destination.point, max_approach, FULL_RANGE)
        prepared = []
        for station in candidates:
            anchor = graph.station_anchor(router._anchors[station["id"]])
            if anchor is None:
                continue
            approaches = []
            exits = {}
            for side, can_enter in ((anchor.u, anchor.enter_u), (anchor.v, anchor.enter_v)):
                if not can_enter or not tuple(anchor.departure_arcs(side)):
                    continue
                first_short = search(origin, anchor, max_approach, nearest=True, enter_side=side)
                if first_short is None and graph.truncated:
                    first_short = search(origin, anchor, max_approach, first_feasible=True, enter_side=side)
                if first_short is None:
                    continue
                leave_side = None if anchor.turnaround else side
                if leave_side not in exits:
                    last = search(anchor, destination, FULL_RANGE, leave_side=leave_side)
                    if last is None:
                        last = search(anchor, destination, FULL_RANGE, nearest=True, leave_side=leave_side)
                    if last is None and graph.truncated:
                        last = search(anchor, destination, FULL_RANGE, first_feasible=True, leave_side=leave_side)
                    exits[leave_side] = last
                last = exits[leave_side]
                if last is None:
                    continue
                first_preferred = search(origin, anchor, max_approach, enter_side=side)
                approaches.append((first_short, first_preferred, last))
            prepared.append(PreparedStation(station, aerial_m(origin.point, anchor.point), tuple(approaches)))
        graph.adjacent.cache_clear()
    return {
        "origin": origin, "destination": destination, "direct": direct_legs, "stations": prepared,
        "roadSearches": searches, "roadLimitHits": limit_hits, "poolWasCapped": candidate_bound,
        "preparationSeconds": (perf_counter_ns() - started) / 1e9,
    }


def make_plan(prepared: dict, soc: int, cap: int):
    initial = BATTERY * soc / 100
    reserve = BATTERY * RESERVE
    initial_range = initial / VEHICLE.energy_per_m
    direct = next((leg for leg in prepared["direct"] if leg.metres <= (initial - reserve) / VEHICLE.energy_per_m), None)
    candidates = [] if direct else [
        station for station in prepared["stations"] if station.lower_distance_m <= initial_range
    ][:cap]
    options = [DrivingOption(direct)] if direct else []
    for station in candidates:
        for first_short, first_preferred, last in station.approaches:
            first = first_preferred if first_preferred and first_preferred.metres <= initial_range else first_short
            if first.metres > initial_range:
                continue
            charge = max(0.0, reserve + (first.metres + last.metres) * VEHICLE.energy_per_m - initial)
            if charge <= 1e-9:
                # An already feasible drive through the anchor skips the charging queue.
                geometry = first.geometry + (last.geometry[1:] if first.geometry[-1] == last.geometry[0] else last.geometry)
                options.append(DrivingOption(DrivingLeg(first.metres + last.metres, first.seconds + last.seconds,
                                                        geometry, last.entry_side, first.motorway_metres + last.motorway_metres,
                                                        first.tolled_metres + last.tolled_metres)))
                continue
            duration = charge * 3600 / VEHICLE.charge_power_kw(station.station["powerKw"])
            options.append(DrivingOption(first, last, station.station, charge, duration))
    return DrivingPlan(prepared["origin"], prepared["destination"], tuple(options), len(candidates), bool(prepared["roadLimitHits"]))


def route_record(option: DrivingOption | None, seed: int | None):
    if option is None:
        return None
    station = option.station
    value = EVRouter._summary("", option, seed)
    legs = (option.first, option.last) if option.last else (option.first,)
    return {
        "stationId": station["id"] if station else None,
        "stationName": station["name"] if station else None,
        "chargeKwh": round(option.charge_kwh, 4),
        "journeySeconds": value["totalSeconds"],
        "driveSeconds": round(option.seconds, 2),
        "waitSeconds": wait_seconds(seed, station["id"]) if station else 0,
        "estimatedChargeWon": value["totalCostWon"],
        "distanceKm": round(option.metres / 1000, 4),
        "motorwayKm": round(sum(leg.motorway_metres for leg in legs) / 1000, 4),
        "mappedTollKm": round(sum(leg.tolled_metres for leg in legs) / 1000, 4),
    }


def measure(prepared: dict, profile: str, soc: int, cap: int, seed: int | None, repeats: int, calls: int):
    plan = make_plan(prepared, soc, cap)
    graph = build_candidate_graph(plan, seed)

    def pick(algorithm):
        return search_candidate_graph(graph, algorithm=algorithm, objective="time")

    # Verify before timing. Dijkstra and A* may choose different equal-cost plans.
    results = {a: pick(a) for a in ALGORITHMS}
    routes = {a: route_record(results[a][0], seed) for a in ALGORITHMS}
    objectives = [(results[a][0].seconds + results[a][0].charge_seconds + routes[a]["waitSeconds"])
                  if routes[a] else None for a in ALGORITHMS]
    if (objectives[0] is None) != (objectives[1] is None) or (
        objectives[0] is not None and abs(objectives[0] - objectives[1]) > 1e-7
    ):
        raise ValueError(f"A* and Dijkstra differ in total time on {profile} at {soc}% / cap {cap} / seed {seed}: {objectives}")
    if profile == "toll-free" and any(row and row["mappedTollKm"] > 0 for row in routes.values()):
        raise ValueError("Toll-free profile chose a segment marked as tolled")

    times = {a: [] for a in ALGORITHMS}
    for repeat in range(repeats):
        order = ALGORITHMS if (repeat + soc // 5 + cap + (seed or 0)) % 2 == 0 else ALGORITHMS[::-1]
        for algorithm in order:
            start = perf_counter_ns()
            for _ in range(calls):
                pick(algorithm)
            times[algorithm].append(round((perf_counter_ns() - start) / calls / 1_000, 4))

    return {
        "socPercent": soc, "candidateCap": cap, "seed": seed, "screenedStations": plan.candidate_count,
        "feasibleStations": len({option.station["id"] for option in plan.options if option.station}),
        "chargingOptions": sum(option.station is not None for option in plan.options),
        "outcome": "no-route" if not routes["dijkstra"] else "charging" if routes["dijkstra"]["stationId"] else "direct",
        "algorithms": {a: {"result": routes[a], "expandedStates": results[a][1],
                            "searchMicroseconds": times[a]} for a in ALGORITHMS},
    }


def metrics(rows):
    return {
        "cases": len(rows), "charging": sum(row["outcome"] == "charging" for row in rows),
        "direct": sum(row["outcome"] == "direct" for row in rows),
        "noRoute": sum(row["outcome"] == "no-route" for row in rows),
        "medianScreenedStations": median(row["screenedStations"] for row in rows) if rows else None,
        "medianFeasibleStations": median(row["feasibleStations"] for row in rows) if rows else None,
        "search": search_stats(rows),
        "chargingSearch": search_stats([row for row in rows if row["outcome"] == "charging"]),
    }


def search_stats(rows):
    if not rows:
        return None
    output = {}
    for algorithm in ALGORITHMS:
        sizes = [row["algorithms"][algorithm]["expandedStates"] for row in rows]
        timings = [median(row["algorithms"][algorithm]["searchMicroseconds"]) for row in rows]
        output[algorithm] = {"medianUs": round(median(timings), 3),
                             "p95Us": round(quantiles(timings, n=20, method="inclusive")[18] if len(timings) > 1 else timings[0], 3),
                             "states": sum(sizes)}
    return output


def summarize(jobs):
    rows = [row for job in jobs for row in job["rows"]]
    return {
        "overall": metrics(rows),
        "byProfile": {p: metrics([row for job in jobs if job["profile"] == p for row in job["rows"]]) for p in PROFILES},
        "bySoc": {soc: metrics([row for row in rows if row["socPercent"] == soc]) for soc in SOC_LEVELS},
        "byCap": {cap: metrics([row for row in rows if row["candidateCap"] == cap]) for cap in CAPS},
        "byFeasibleStations": {n: metrics([row for row in rows if row["feasibleStations"] == n])
                               for n in sorted({row["feasibleStations"] for row in rows})},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trips", nargs="+", choices=[trip.id for trip in TRIPS], default=["U1", "U2", "I1", "I2", "H1", "H4"])
    parser.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(PROFILES))
    parser.add_argument("--pbf", type=Path, default=DATA / "raw" / "osm" / "south-korea-261128.osm.pbf")
    parser.add_argument("--data", type=Path, default=DATA / "processed")
    parser.add_argument("--output", type=Path, default=PROJECT / "experiments" / "road-profile-performance.json")
    parser.add_argument("--road-limit", type=int, default=160_000)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--repeats", type=int, default=12)
    parser.add_argument("--calls", type=int, default=12)
    args = parser.parse_args()
    if min(args.workers, args.road_limit, args.calls) < 1 or args.repeats < 2 or args.repeats % 2:
        parser.error("workers, road limit and calls must be positive, and repeats must be a positive even number")
    trips = [trip for trip in TRIPS if trip.id in args.trips]
    database = (args.data / "road-graph.sqlite").resolve()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        provenance = dict(connection.execute("SELECT key, value FROM metadata"))
    if (provenance.get("source_file"), provenance.get("source_size_bytes")) != (args.pbf.name, str(args.pbf.stat().st_size)):
        parser.error("the PBF must match the source snapshot of the routing database")
    print(f"Reading the toll overlay from {args.pbf.name}", flush=True)
    toll_index = load_toll_index(args.pbf)
    settings = {"vehicle": VEHICLE.name, "batteryKwh": BATTERY, "socLevels": SOC_LEVELS, "maximumCharges": 1,
                "reserve": RESERVE, "profiles": args.profiles, "caps": CAPS, "seeds": [None, *SEEDS],
                "roadExpansionLimitPerSearch": args.road_limit, "timedBlocksPerAlgorithm": args.repeats,
                "callsPerTimedBlock": args.calls, "python": platform.python_version(), "platform": platform.platform(),
                "processor": platform.processor(), "nonMotorwayTimeFactor": NON_MOTORWAY_TIME_FACTOR,
                "useFirstFeasibleRoadFallback": True, "waitOnZeroCharge": False,
                "taggedTollWayCount": len(toll_index.forward_ways | toll_index.backward_ways),
                "mappedPaymentNodes": len(toll_index.payment_nodes),
                "inputPbf": args.pbf.name, "inputPbfSize": args.pbf.stat().st_size,
                "sourceSnapshotUtc": provenance.get("source_snapshot_utc"), "roadGraphSize": database.stat().st_size}

    with ProcessPoolExecutor(max_workers=args.workers, initializer=open_worker, initargs=(toll_index, args.road_limit)) as executor:
        futures = {executor.submit(prepare_job, trip, p, args.data, args.road_limit): (trip, p)
                   for trip in trips for p in args.profiles}
        preparations = {}
        for future in as_completed(futures):
            trip, profile = futures[future]
            prepared = future.result()
            preparations[trip.id, profile] = prepared
            print(f"{len(preparations)}/{len(futures)} {trip.id} {profile} road preparation {prepared['preparationSeconds']:.1f}s, {prepared['roadLimitHits']} limits", flush=True)

    # Time the algorithms in one process, after all road workers have exited.
    jobs = []
    for trip in trips:
        for profile in args.profiles:
            prepared = preparations[trip.id, profile]
            rows = [measure(prepared, profile, soc, cap, seed, args.repeats, args.calls)
                    for soc in SOC_LEVELS for cap in CAPS for seed in (None, *SEEDS)]
            jobs.append({"tripId": trip.id, "category": trip.category, "profile": profile,
                         "origin": trip.origin[0], "destination": trip.destination[0],
                         **{key: prepared[key] for key in ("roadSearches", "roadLimitHits", "poolWasCapped", "preparationSeconds")},
                         "rows": rows})
            print(f"{len(jobs)}/{len(preparations)} {trip.id} {profile} {len(rows)} measured", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        json.dump({"settings": settings, "summary": summarize(jobs), "jobs": jobs}, output, ensure_ascii=False, separators=(",", ":"))
    temporary.replace(args.output)
    print(args.output)


if __name__ == "__main__":
    main()

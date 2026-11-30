"""Compare nearest-first and minimum-total-time using the local routing data."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean, median

import route_engine
from route_engine import (
    ENERGY_PER_M,
    MAX_CANDIDATES,
    POWER_LIMIT_KW,
    RESERVE,
    SEEDS,
    EVRouter,
    select_charging_strategies,
)


@dataclass(frozen=True)
class Trip:
    id: str
    category: str
    origin: tuple[str, float, float]
    destination: tuple[str, float, float]
    corridor: str | None = None


TRIPS = (
    Trip("U1", "도심", ("서울시청", 37.566295, 126.977945), ("김포공항역", 37.5623275, 126.8019608)),
    Trip("U2", "도심", ("부산시청", 35.179820, 129.075087), ("다대포해수욕장역", 35.0481953, 128.9660188)),
    Trip("U3", "도심", ("대구시청", 35.871435, 128.601435), ("설화명곡역", 35.7987045, 128.489321)),
    Trip("U4", "도심", ("광주송정역", 35.1377072, 126.7901098), ("문화전당역", 35.1466782, 126.9198143)),
    Trip("I1", "도시간", ("대전시청", 36.35044, 127.38455), ("청주시청", 36.64241, 127.489)),
    Trip("I2", "도시간", ("춘천시청", 37.881310, 127.729970), ("홍천군청", 37.6972227, 127.8887607)),
    Trip("I3", "도시간", ("전주시청", 35.824194, 127.147953), ("김제시립도서관", 35.79887, 126.892415)),
    Trip("I4", "도시간", ("경주시외버스터미널", 35.8397837, 129.2024452), ("포항역", 36.0712333, 129.3426784)),
    Trip("H1", "고속도로", ("원주시청", 37.3419675, 127.9196252), ("강릉시청", 37.7519368, 128.8758645), "영동고속도로"),
    Trip("H2", "고속도로", ("진주역", 35.1501201, 128.1183494), ("순천역", 34.9458107, 127.5040597), "남해고속도로"),
    Trip("H3", "고속도로", ("전주역", 35.8500537, 127.1623649), ("광주송정역", 35.1377072, 126.7901098), "호남고속도로"),
    Trip("H4", "고속도로", ("김천구미역", 36.1130256, 128.1806889), ("경주역", 35.7982689, 129.1389632), "경부고속도로"),
)
BATTERY_KWH = 60
SOC_LEVELS = (8, 13, 25, 45)
PROJECT_DIR = Path(__file__).resolve().parent


def option_record(option, seed):
    if option is None:
        return None
    result = EVRouter._summary("", option, seed)
    return {
        "stop": result["stop"],
        "firstLegKm": round(option.first.metres / 1000, 3),
        "totalKm": round(option.metres / 1000, 3),
        "driveSeconds": round(option.seconds, 2),
        "chargeSeconds": round(option.charge_seconds, 2),
        "totalSeconds": result["totalSeconds"],
    }


def run_trip(data_dir: Path, trip: Trip, soc: int, road_expansions: int, plan_expansions: int) -> dict:
    route_engine.MAX_ROUTE_EXPANSIONS = road_expansions
    route_engine.MAX_PLAN_EXPANSIONS = plan_expansions
    router = EVRouter(data_dir)
    plan = router._drive(trip.origin[1:], trip.destination[1:], BATTERY_KWH, BATTERY_KWH * soc / 100)
    stations = {option.station["id"] for option in plan.options if option.station}
    scenarios = []
    for seed in (None, *SEEDS):
        nearest, fastest = select_charging_strategies(plan, seed)
        nearest_result = option_record(nearest, seed)
        fastest_result = option_record(fastest, seed)
        gap = None
        if nearest_result is not None and fastest_result is not None:
            gap = round(nearest_result["totalSeconds"] - fastest_result["totalSeconds"], 2)
            if gap < 0:
                raise ValueError(f"Minimum-time strategy was slower on {trip.id}, SOC {soc}, seed {seed}")
        scenarios.append({"seed": seed, "nearest": nearest_result, "fastest": fastest_result, "gapSeconds": gap})

    return {
        "tripId": trip.id,
        "category": trip.category,
        "socPercent": soc,
        "outcome": "charge" if stations else "direct" if plan.options else "no_route",
        "candidateCount": plan.candidate_count,
        "feasibleStationCount": len(stations),
        "searchLimited": plan.truncated,
        "scenarios": scenarios,
    }


def summarize(cases: list[dict], *, zero_wait: bool) -> dict:
    comparisons = [
        scenario
        for case in cases if case["outcome"] == "charge"
        for scenario in case["scenarios"]
        if (scenario["seed"] is None) == zero_wait
    ]
    gaps = [scenario["gapSeconds"] for scenario in comparisons]
    positive_gaps = [gap for gap in gaps if gap > 0]
    return {
        "tripSocCount": len(cases),
        "noRouteCount": sum(case["outcome"] == "no_route" for case in cases),
        "noRouteWithSearchLimitCount": sum(case["outcome"] == "no_route" and case["searchLimited"] for case in cases),
        "directCount": sum(case["outcome"] == "direct" for case in cases),
        "chargeCount": sum(case["outcome"] == "charge" for case in cases),
        "chargeWithMultipleStationsCount": sum(case["feasibleStationCount"] > 1 for case in cases),
        "chargingScenarioCount": len(gaps),
        "nearestOptimalCount": len(gaps) - len(positive_gaps),
        "meanGapSeconds": round(mean(gaps), 2) if gaps else None,
        "medianGapSeconds": round(median(gaps), 2) if gaps else None,
        "meanPositiveGapSeconds": round(mean(positive_gaps), 2) if positive_gaps else None,
        "maxGapSeconds": max(gaps, default=None),
    }


def both_wait_conditions(cases: list[dict]) -> dict:
    return {"zeroWait": summarize(cases, zero_wait=True), "seededWait": summarize(cases, zero_wait=False)}


def main():
    categories = tuple(dict.fromkeys(trip.category for trip in TRIPS))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=PROJECT_DIR.parents[1] / "data" / "ev" / "processed")
    parser.add_argument("--output", type=Path, default=PROJECT_DIR / "experiments" / "charging-strategies.json")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--category", choices=categories)
    parser.add_argument("--trip", choices=[trip.id for trip in TRIPS])
    parser.add_argument("--soc", type=int, choices=SOC_LEVELS)
    parser.add_argument("--road-expansions", type=int, default=route_engine.MAX_ROUTE_EXPANSIONS)
    parser.add_argument("--plan-expansions", type=int, default=route_engine.MAX_PLAN_EXPANSIONS)
    args = parser.parse_args()
    if min(args.workers, args.road_expansions, args.plan_expansions) < 1:
        parser.error("worker and search limits must be positive")

    trips = [
        trip for trip in TRIPS
        if (args.category is None or trip.category == args.category)
        and (args.trip is None or trip.id == args.trip)
    ]
    if not trips:
        parser.error("No trips match the selected category and trip ID")
    soc_levels = SOC_LEVELS if args.soc is None else (args.soc,)
    matrix = [(trip, soc) for trip in trips for soc in soc_levels]
    results = {}
    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        pending = {
            executor.submit(run_trip, args.data, trip, soc, args.road_expansions, args.plan_expansions): (trip.id, soc)
            for trip, soc in matrix
        }
        for completed in as_completed(pending):
            key = pending[completed]
            case = completed.result()
            results[key] = case
            print(f"[{len(results)}/{len(matrix)}] {key[0]} {key[1]}% {case['outcome']} "
                  f"stations={case['feasibleStationCount']} limited={case['searchLimited']}", flush=True)

    cases = [results[trip.id, soc] for trip, soc in matrix]
    output = {
        "settings": {
            "batteryKwh": BATTERY_KWH,
            "socLevels": soc_levels,
            "seeds": SEEDS,
            "zeroWaitSeed": None,
            "maxChargingStops": 1,
            "maxCandidates": MAX_CANDIDATES,
            "energyKwhPerKm": ENERGY_PER_M * 1000,
            "arrivalReservePercent": RESERVE * 100,
            "maxVehicleChargeKw": POWER_LIMIT_KW,
            "roadExpansionLimit": args.road_expansions,
            "planExpansionLimit": args.plan_expansions,
        },
        "trips": [asdict(trip) for trip in trips],
        "summary": {
            "overall": both_wait_conditions(cases),
            "byCategory": {
                category: both_wait_conditions([case for case in cases if case["category"] == category])
                for category in dict.fromkeys(trip.category for trip in trips)
            },
            "bySoc": {
                str(soc): both_wait_conditions([case for case in cases if case["socPercent"] == soc])
                for soc in soc_levels
            },
        },
        "cases": cases,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()

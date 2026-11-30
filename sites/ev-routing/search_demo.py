"""Expose the production SOC search on a small simulated graph for replay."""

from __future__ import annotations

from functools import cache

from multi_stop_optimizer import ALGORITHMS, ARRIVAL_RESERVE_PERCENT, VEHICLE, optimize, optimize_incremental


START_SOC = 16
NODES = (
    {"id": "start", "label": "출발", "kind": "origin", "x": 0.10, "y": 0.50},
    {"id": "slow", "label": "완속 충전소", "kind": "station", "x": 0.36, "y": 0.23},
    {"id": "fast", "label": "급속 충전소", "kind": "station", "x": 0.36, "y": 0.77},
    {"id": "merge", "label": "합류 교차로", "kind": "junction", "x": 0.66, "y": 0.50},
    {"id": "finish", "label": "도착", "kind": "destination", "x": 0.90, "y": 0.50},
)
ROADS = (
    ("start", "slow", 5, 300),
    ("start", "fast", 14, 620),
    ("slow", "merge", 13, 570),
    ("fast", "merge", 16, 650),
    ("merge", "finish", 36, 1500),
)
EXAMPLES = (
    ("normal", "대기 없음", "두 충전소를 대기 없이 이용할 수 있습니다.", 0, None),
    ("charging-wait", "급속 충전 대기", "급속 충전소에 모의 대기 45분을 적용합니다.", 45 * 60, None),
    ("road-closure", "급속 경로 통제", "급속 충전소에서 합류 교차로로 이어지는 도로를 통제합니다.", 0, ("fast", "merge")),
    ("short-charging-wait", "급속 충전 5분 대기", "급속 충전소에 모의 대기 5분을 적용합니다.", 5 * 60, None),
)


@cache
def search_demo() -> dict:
    scenarios = []
    for key, label, description, wait, closed_road in EXAMPLES:
        station_input = {
            "slow": {"name": "완속 충전소", "powerKw": 7, "waitSeconds": 0},
            "fast": {"name": "급속 충전소", "powerKw": 50, "waitSeconds": wait},
        }
        legs = [
            {"from": origin, "to": destination, "distanceKm": distance, "driveSeconds": seconds,
             "closed": (origin, destination) == closed_road}
            for origin, destination, distance, seconds in ROADS
        ]
        problem = {
            "origin": "start",
            "destination": "finish",
            "initialSocPercent": START_SOC,
            "stations": station_input,
            "legs": [leg for leg in legs if not leg["closed"]],
        }
        algorithms = []
        for algorithm in ALGORITHMS:
            trace = []
            result = optimize(problem, algorithm=algorithm, trace=trace)
            algorithms.append({"key": algorithm, **result, "trace": trace})
        incremental_trace = []
        incremental_result = optimize_incremental(problem, trace=incremental_trace)
        algorithms.append({"key": "incremental-astar", **incremental_result, "trace": incremental_trace})

        scenarios.append({
            "id": key,
            "label": label,
            "description": description,
            "origin": problem["origin"],
            "destination": problem["destination"],
            "initialSocPercent": START_SOC,
            "arrivalReservePercent": ARRIVAL_RESERVE_PERCENT,
            "batteryKwh": VEHICLE.battery_kwh,
            "nodes": NODES,
            "legs": legs,
            "stations": {
                node: {"ratedPowerKw": station["powerKw"], "waitSeconds": station["waitSeconds"],
                       "effectivePowerKw": VEHICLE.charge_power_kw(station["powerKw"])}
                for node, station in station_input.items()
            },
            "algorithms": algorithms,
        })
    return {"defaultScenario": EXAMPLES[0][0], "scenarios": scenarios}

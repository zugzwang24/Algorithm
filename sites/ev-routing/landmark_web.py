"""Replay a multi-stop experiment with user-selected battery constraints."""

from functools import lru_cache
from pathlib import Path
from time import perf_counter_ns

from multi_stop_optimizer import optimize, optimize_incremental
from run_multi_stop_benchmark import benchmark_inputs, compact_route


@lru_cache(maxsize=2)
def _journeys(path: Path, modification_time: int):
    journeys = {}
    for case, graph in benchmark_inputs([path]):
        key = f"{case['networkId']}/{case['tripId']}"
        if key not in journeys:
            journeys[key] = (case, graph)
    return journeys


def landmark_research(path: Path, params: dict[str, list[str]]):
    journeys = _journeys(path, path.stat().st_mtime_ns)
    if not params:
        return {"journeys": [
            {"id": key, "origin": case["originName"], "destination": case["destinationName"],
             "network": case["networkId"], "legs": case["roadLegCount"]}
            for key, (case, _) in journeys.items()
        ]}
    try:
        key = params["journey"][0]
        _, source = journeys[key]
        initial = int(params["soc"][0])
        reserve = int(params["reserve"][0])
        curve = params["curve"][0]
        grid = float(params["step"][0])
        seed = int(params["seed"][0])
    except (IndexError, KeyError, ValueError):
        raise ValueError("등록된 여정과 입력 조건을 선택해 주세요.") from None
    if not (0 <= initial <= 100 and reserve in (0, 5) and grid in (0.5, 1)
            and curve in ("constant", "taper-sensitivity") and 0 <= seed <= 10):
        raise ValueError("배터리, 충전 모형, 대기 조건의 범위를 확인해 주세요.")
    problem = {**source, "initialSocPercent": initial, "batteryModel": {
        "chargeArrivalReservePercent": reserve, "chargingCurve": curve, "socStepPercent": grid}}
    results = []
    for method in ("dijkstra", "astar", "incremental-astar", "greedy"):
        start = perf_counter_ns()
        if method == "incremental-astar":
            result = optimize_incremental(problem, seed=seed or None)
        else:
            result = optimize(problem, algorithm=method, seed=seed or None)
        duration = (perf_counter_ns() - start) / 1e6
        results.append({"method": method, "plan": compact_route(result), "milliseconds": round(duration, 3),
                        "expanded": result["expandedStates"], "generated": result["generatedCandidates"]})
    return {"results": results, "legs": len(source["legs"])}

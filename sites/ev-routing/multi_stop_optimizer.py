"""Find a minimum-time Ray EV itinerary on a supplied directed road-leg graph."""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from heapq import heappop, heappush
from itertools import count
from pathlib import Path
from typing import NamedTuple

from route_engine import RESERVE, SEEDS, VEHICLE_PROFILES, wait_seconds


VEHICLE = VEHICLE_PROFILES["ray-ev"]
assert VEHICLE.battery_kwh is not None
KWH_PER_PERCENT = VEHICLE.battery_kwh / 100
EFFICIENCY_KM_PER_KWH = 1 / (1000 * VEHICLE.energy_per_m)
# Decimal vehicle specifications imply an exact distance for one percent.
KM_PER_PERCENT = Fraction(str(VEHICLE.battery_kwh)) * Fraction(str(EFFICIENCY_KM_PER_KWH)) / 100
SOC_GRID_UNITS = {1: 1, 0.5: 2, 0.1: 10}
ARRIVAL_RESERVE_PERCENT = round(100 * RESERVE)
ALGORITHMS = ("dijkstra", "astar", "greedy")


@dataclass(frozen=True)
class BatteryModel:
    """The optional taper is a sensitivity assumption, not a measured vehicle curve."""

    soc_step_percent: float = 1
    charge_arrival_reserve_percent: int = 0
    charging_curve: str = "constant"

    @classmethod
    def from_problem(cls, problem):
        raw = problem.get("batteryModel", {})
        if not isinstance(raw, dict):
            raise ValueError("batteryModel must be an object")
        step = raw.get("socStepPercent", 1)
        reserve = raw.get("chargeArrivalReservePercent", 0)
        curve = raw.get("chargingCurve", "constant")
        if type(step) not in (float, int) or step not in SOC_GRID_UNITS:
            raise ValueError("socStepPercent must be 1, 0.5 or 0.1")
        if type(reserve) is not int or not 0 <= reserve <= 100:
            raise ValueError("chargeArrivalReservePercent must be a whole percentage from 0 to 100")
        if curve not in ("constant", "taper-sensitivity"):
            raise ValueError("chargingCurve must be constant or taper-sensitivity")
        return cls(1 if step == 1 else step, reserve, curve)

    @property
    def levels_per_percent(self):
        return SOC_GRID_UNITS[self.soc_step_percent]

    def percent(self, levels):
        return levels if self.soc_step_percent == 1 else levels / self.levels_per_percent

    def vehicle_power_bands(self):
        if self.charging_curve == "constant":
            return ((100, VEHICLE.power_limit_kw),)
        return ((80, VEHICLE.power_limit_kw), (90, 25), (100, 15))


DEFAULT_BATTERY_MODEL = BatteryModel()


# Solver-internal SOC fields store integer grid steps. With a half-point grid, 40
# steps represent 20%. Public settings, replay records and trip steps use percent.
@dataclass(frozen=True)
class RoadLeg:
    target: str
    distance_km: float
    drive_seconds: float
    used_percent: int


@dataclass(frozen=True)
class ChargingStation:
    name: str
    station_id: str
    power_kw: float
    wait_seconds: float


# Both A* formulations use the same tuple-backed keys in runtime comparisons.
class State(NamedTuple):
    node: str
    soc_percent: int
    stops_left: int | None


class _IncrementalState(NamedTuple):
    node: str
    soc_percent: int
    stops_left: int | None
    plugged: bool = False


@dataclass(frozen=True)
class Step:
    departure_soc_percent: int
    leg: RoadLeg
    wait_seconds: float
    charge_seconds: float


def _number(value, label: str, *, positive: bool = False) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise ValueError(f"{label} must be a finite {'positive' if positive else 'nonnegative'} number")
    return float(value)


def _node(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _read_graph(problem: dict, seed: int | None, model=DEFAULT_BATTERY_MODEL):
    stations = {}
    for node, item in problem["stations"].items():
        _node(node, "station node")
        name = _node(item["name"], "station name")
        station_id = _node(item.get("stationId", node), "station ID")
        power = _number(item["powerKw"], "station power", positive=True)
        wait = _number(item.get("waitSeconds", 0), "charging wait")
        if seed is not None:
            wait = wait_seconds(seed, station_id)
        stations[node] = ChargingStation(name, station_id, VEHICLE.charge_power_kw(power), wait)

    outgoing = defaultdict(list)
    km_per_step = KM_PER_PERCENT / model.levels_per_percent
    for item in problem["legs"]:
        source = _node(item["from"], "road-leg origin")
        target = _node(item["to"], "road-leg destination")
        distance = _number(item["distanceKm"], "road-leg distance")
        seconds = _number(item["driveSeconds"], "road-leg drive time", positive=True)
        # Round the recorded decimal distance, not a binary approximation at a grid boundary.
        numerator, denominator = Decimal(str(distance)).as_integer_ratio()
        n, d = numerator * km_per_step.denominator, denominator * km_per_step.numerator
        outgoing[source].append(RoadLeg(target, distance, seconds, (n + d - 1) // d))
    return stations, outgoing


def _reverse_distances(incoming, destination, cost):
    distances = {destination: 0}
    queue = [(0, destination)]
    while queue:
        distance, node = heappop(queue)
        if distance != distances[node]:
            continue
        for source, leg in incoming.get(node, ()):
            candidate = distance + cost(leg)
            if candidate < distances.get(source, math.inf):
                distances[source] = candidate
                heappush(queue, (candidate, source))
    return distances


def _time_costs(stations, outgoing, model=DEFAULT_BATTERY_MODEL):
    # Compare exact times, including ties between different allocations of the same charge.
    drive_seconds = {leg.drive_seconds for legs in outgoing.values() for leg in legs}
    wait_seconds = {station.wait_seconds for station in stations.values()}
    powers = {VEHICLE.power_limit_kw, *(station.power_kw for station in stations.values())}
    powers = {min(power, cap) for power in powers for _, cap in model.vehicle_power_bands()}
    charge_factor = Fraction(str(VEHICLE.battery_kwh)) * 3_600 / (100 * model.levels_per_percent)
    drive = {seconds: Fraction(str(seconds)) for seconds in drive_seconds}
    waits = {seconds: Fraction(str(seconds)) for seconds in wait_seconds}
    charge = {power: charge_factor / Fraction(str(power)) for power in powers}
    ticks_per_second = math.lcm(*(cost.denominator for costs in (drive, waits, charge) for cost in costs.values()))

    def as_ticks(costs):
        return {key: cost.numerator * (ticks_per_second // cost.denominator) for key, cost in costs.items()}

    return ticks_per_second, as_ticks(drive), as_ticks(waits), as_ticks(charge)


def _charge_prefixes(stations, charge_ticks, model):
    # Prefix differences integrate a fixed or tapered charging curve in exact integer ticks.
    prefixes = {}
    for power in {station.power_kw for station in stations.values()}:
        prefix = [0]
        for end_percent, cap in model.vehicle_power_bands():
            per_step = charge_ticks[min(power, cap)]
            for _ in range(len(prefix) - 1, end_percent * model.levels_per_percent):
                prefix.append(prefix[-1] + per_step)
        prefixes[power] = prefix
    return prefixes


def _remaining_time_estimate(outgoing, destination, drive_ticks, fastest_charge_ticks,
                             arrival_levels=ARRIVAL_RESERVE_PERCENT):
    incoming = defaultdict(list)
    for source, legs in outgoing.items():
        for leg in legs:
            incoming[leg.target].append((source, leg))
    drive_bound = _reverse_distances(incoming, destination, lambda leg: drive_ticks[leg.drive_seconds])
    energy_bound = _reverse_distances(incoming, destination, lambda leg: leg.used_percent)

    def estimate(state: State | _IncrementalState) -> int | float:
        # Drive and energy can use different relaxed paths. Each is a lower bound.
        if state.node not in drive_bound:
            return math.inf
        energy_deficit = max(0, energy_bound[state.node] + arrival_levels - state.soc_percent)
        return drive_bound[state.node] + energy_deficit * fastest_charge_ticks

    return estimate


def _charge_result(station, charged_levels, wait_seconds, charge_seconds, model):
    energy = model.percent(charged_levels) * KWH_PER_PERCENT
    result = {
        "name": station.name,
        "stationId": station.station_id,
        "effectivePowerKw": station.power_kw,
        "energyKwh": round(energy, 4 if model.levels_per_percent == 10 else 3),
        "waitSeconds": wait_seconds,
        "chargeSeconds": round(charge_seconds, 2),
    }

    if model.charging_curve != "constant":
        result["peakPowerKw"] = station.power_kw
        result["effectivePowerKw"] = round(energy * 3600 / charge_seconds, 3)
    return result


def _charged_at(previous, step, stations, model):
    charged_percent = step.departure_soc_percent - previous.soc_percent
    if not charged_percent:
        return None
    return _charge_result(stations[previous.node], charged_percent, step.wait_seconds, step.charge_seconds, model)


def _step_result(previous, state, step, stations, model):
    return {
        "from": previous.node,
        "to": state.node,
        "distanceKm": step.leg.distance_km,
        "driveSeconds": step.leg.drive_seconds,
        "startSocPercent": model.percent(previous.soc_percent),
        "departureSocPercent": model.percent(step.departure_soc_percent),
        "arrivalSocPercent": model.percent(state.soc_percent),
        "charge": _charged_at(previous, step, stations, model),
    }


def _itinerary(goal, parents, stations, model) -> list[dict]:
    steps = []
    state = goal
    while state in parents:
        previous, step = parents[state]
        steps.append(_step_result(previous, state, step, stations, model))
        state = previous
    return list(reversed(steps))


def _incremental_itinerary(goal, parents, stations, prefixes, ticks_per_second, model) -> list[dict]:
    steps = []
    state = goal
    while state in parents:
        departure, leg = parents[state]
        assert leg is not None
        previous = departure
        while previous.plugged:
            previous, charging_leg = parents[previous]
            assert charging_leg is None
        wait = charge_seconds = 0
        if departure.plugged:
            station = stations[departure.node]
            wait = station.wait_seconds
            prefix = prefixes[station.power_kw]
            charge_seconds = (prefix[departure.soc_percent] - prefix[previous.soc_percent]) / ticks_per_second
        step = Step(departure.soc_percent, leg, wait, charge_seconds)
        steps.append(_step_result(previous, state, step, stations, model))
        state = previous
    return list(reversed(steps))


def _search_inputs(problem, max_stops, seed, model):
    if max_stops is not None and (type(max_stops) is not int or max_stops < 0):
        raise ValueError("max_stops must be a nonnegative integer")
    if seed is not None and (type(seed) is not int or seed not in SEEDS):
        raise ValueError("seed must be an integer from 1 through 10")
    initial_soc = problem.get("initialSocPercent", 13)
    if type(initial_soc) not in (int, float) or not 0 <= initial_soc <= 100:
        raise ValueError("initialSocPercent must fall on the selected SOC grid between 0 and 100")
    initial_levels = Fraction(str(initial_soc)) * model.levels_per_percent
    if initial_levels.denominator != 1:
        raise ValueError("initialSocPercent must fall on the selected SOC grid between 0 and 100")

    origin = _node(problem["origin"], "origin")
    destination = _node(problem["destination"], "destination")
    return origin, destination, int(initial_levels)


def optimize(
    problem: dict, *, max_stops: int | None = None, seed: int | None = None,
    algorithm: str = "dijkstra", trace: list[dict] | None = None,
) -> dict:
    """Search the SOC graph, optionally recording each selected state for replay."""
    if algorithm not in ALGORITHMS:
        raise ValueError(f"algorithm must be one of {', '.join(ALGORITHMS)}")
    model = BatteryModel.from_problem(problem)
    origin, destination, initial_levels = _search_inputs(problem, max_stops, seed, model)
    units = model.levels_per_percent
    arrival_levels = ARRIVAL_RESERVE_PERCENT * units
    charging_reserve = model.charge_arrival_reserve_percent * units
    stations, outgoing = _read_graph(problem, seed, model)
    time_costs = _time_costs(stations, outgoing, model)
    ticks_per_second, drive_ticks, wait_ticks, charge_ticks = time_costs
    prefixes = _charge_prefixes(stations, charge_ticks, model)
    estimate = None
    if algorithm != "dijkstra":
        estimate = _remaining_time_estimate(outgoing, destination, drive_ticks, charge_ticks[VEHICLE.power_limit_kw], arrival_levels)

    def priority(state: State, cost: tuple[int, int]) -> tuple[int | float, int]:
        if estimate is None:
            return cost
        remaining = estimate(state)
        if algorithm == "astar" and remaining != math.inf:
            # Zero is a lower bound on the number of remaining charging visits.
            elapsed, visits = cost
            return elapsed + remaining, visits
        return remaining, 0

    start = State(origin, initial_levels, max_stops)
    start_cost = (0, 0)
    unreachable_cost = (math.inf, 0)
    costs = {start: start_cost}
    parents = {}
    closed = set()
    order = count()
    queue = [(priority(start, start_cost), next(order), start, start_cost)]
    goal = None
    expanded = candidates = 0
    pushes = 1

    while queue:
        queue_priority, _, state, cost = heappop(queue)
        if state in closed or cost != costs[state]:
            continue
        closed.add(state)
        if trace is not None:
            elapsed, visits = cost
            priority_ticks = queue_priority[0]
            remaining = 0
            if algorithm == "astar":
                remaining = priority_ticks - elapsed
            elif algorithm == "greedy":
                remaining = priority_ticks
            parent = parents.get(state)
            trace.append({
                "node": state.node,
                "fromNode": parent[0].node if parent else None,
                "fromSocPercent": model.percent(parent[0].soc_percent) if parent else None,
                "departureSocPercent": model.percent(parent[1].departure_soc_percent) if parent else None,
                "charge": _charged_at(*parent, stations, model) if parent else None,
                "socPercent": model.percent(state.soc_percent),
                "elapsedSeconds": round(elapsed / ticks_per_second, 2),
                "heuristicSeconds": round(remaining / ticks_per_second, 2) if remaining != math.inf else None,
                "prioritySeconds": round(priority_ticks / ticks_per_second, 2) if priority_ticks != math.inf else None,
                "chargingStops": visits,
                "goal": state.node == destination and state.soc_percent >= arrival_levels,
            })
        if state.node == destination:
            if state.soc_percent >= arrival_levels:
                goal = state
                break
            continue
        expanded += 1
        elapsed, visits = cost
        station = stations.get(state.node)
        can_charge = (station is not None and state.stops_left != 0
                      and (state.soc_percent >= charging_reserve or state is start))
        max_departure_soc = 100 * units if can_charge else state.soc_percent
        prefix = prefixes[station.power_kw] if can_charge else None

        for leg in outgoing[state.node]:
            time_after_drive = elapsed + drive_ticks[leg.drive_seconds]
            reserve = arrival_levels if leg.target == destination else 0
            min_departure_soc = max(state.soc_percent, leg.used_percent + reserve)
            departures = range(min_departure_soc, max_departure_soc + 1)
            candidates += len(departures)
            for departure_soc in departures:
                charged_percent = departure_soc - state.soc_percent
                remaining_stops = state.stops_left
                wait = waiting_time = charging_time = 0
                if charged_percent:
                    assert station is not None
                    wait = station.wait_seconds
                    waiting_time = wait_ticks[wait]
                    charging_time = prefix[departure_soc] - prefix[state.soc_percent]
                    if remaining_stops is not None:
                        remaining_stops -= 1

                # Charge and depart in one step so this visit incurs its wait once.
                target = State(leg.target, departure_soc - leg.used_percent, remaining_stops)
                candidate = (time_after_drive + waiting_time + charging_time, visits + (charged_percent > 0))
                if target not in closed and candidate < costs.get(target, unreachable_cost):
                    costs[target] = candidate
                    parents[target] = (state, Step(departure_soc, leg, wait, charging_time / ticks_per_second))
                    pushes += 1
                    heappush(queue, (priority(target, candidate), next(order), target, candidate))

    steps = _itinerary(goal, parents, stations, model) if goal is not None else []
    return _search_result(origin, destination, model.percent(initial_levels), max_stops, seed, stations, outgoing,
                          model=model, candidates=candidates, pushes=pushes, expanded=expanded, goal=goal, cost=costs.get(goal), steps=steps, time_costs=time_costs)


def _search_result(origin, destination, initial_soc, max_stops, seed, stations, outgoing, *,
                   model, candidates, pushes, expanded, goal, cost, steps, time_costs):
    settings = {
        "vehicle": VEHICLE.name,
        "batteryKwh": VEHICLE.battery_kwh,
        "efficiencyKmPerKwh": EFFICIENCY_KM_PER_KWH,
        "powerLimitKw": VEHICLE.power_limit_kw,
        "initialSocPercent": initial_soc,
        "arrivalReservePercent": ARRIVAL_RESERVE_PERCENT,
        "socStepPercent": model.soc_step_percent,
        "chargeArrivalReservePercent": model.charge_arrival_reserve_percent,
        "chargingCurve": model.charging_curve,
        "roundLegConsumptionUp": True,
        "maxStops": max_stops,
        "seed": seed,
    }
    result = {
        "available": goal is not None,
        "origin": origin,
        "destination": destination,
        "settings": settings,
        "chargingStationCount": len(stations),
        "directedRoadLegCount": sum(map(len, outgoing.values())),
        "expandedStates": expanded,
        "generatedCandidates": candidates,
        "queuePushes": pushes,
    }
    if goal is None:
        return result

    charges = [step["charge"] for step in steps if step["charge"] is not None]
    ticks_per_second, drive_ticks, wait_ticks, _ = time_costs
    elapsed, visits = cost
    drive_time = sum(drive_ticks[step["driveSeconds"]] for step in steps)
    waiting_time = sum(wait_ticks[charge["waitSeconds"]] for charge in charges)
    result.update({
        "totalSeconds": round(elapsed / ticks_per_second, 2),
        "totalTimeTicks": str(elapsed),
        "ticksPerSecond": str(ticks_per_second),
        "driveSeconds": round(drive_time / ticks_per_second, 2),
        "waitSeconds": round(waiting_time / ticks_per_second, 2),
        "chargeSeconds": round((elapsed - drive_time - waiting_time) / ticks_per_second, 2),
        "totalDistanceKm": round(sum(step["distanceKm"] for step in steps), 3),
        "chargingStops": visits,
        "arrivalSocPercent": model.percent(goal.soc_percent),
        "steps": steps,
    })
    return result


def _incremental_trace_row(state, parent, cost, priority_ticks, destination, stations, prefixes,
                           ticks_per_second, model, arrival_levels):
    previous = None
    departure_soc = None
    charge = None
    action = "start"
    if parent is not None:
        previous, leg = parent
        if leg is not None:
            action = "drive"
            departure_soc = previous.soc_percent
        else:
            action = "charge-continue" if previous.plugged else "charge-start"
            station = stations[state.node]
            wait = 0 if previous.plugged else station.wait_seconds
            departure_soc = state.soc_percent
            prefix = prefixes[station.power_kw]
            seconds = (prefix[state.soc_percent] - prefix[previous.soc_percent]) / ticks_per_second
            charge = _charge_result(station, 1, wait, seconds, model)

    elapsed, visits = cost
    finite_priority = priority_ticks != math.inf
    return {
        "node": state.node,
        "fromNode": previous.node if previous is not None else None,
        "fromSocPercent": model.percent(previous.soc_percent) if previous is not None else None,
        "departureSocPercent": model.percent(departure_soc) if departure_soc is not None else None,
        "charge": charge,
        "socPercent": model.percent(state.soc_percent),
        "elapsedSeconds": round(elapsed / ticks_per_second, 2),
        "heuristicSeconds": round((priority_ticks - elapsed) / ticks_per_second, 2) if finite_priority else None,
        "prioritySeconds": round(priority_ticks / ticks_per_second, 2) if finite_priority else None,
        "chargingStops": visits,
        "goal": state.node == destination and state.soc_percent >= arrival_levels,
        "action": action,
    }


def optimize_incremental(
    problem: dict, *, max_stops: int | None = None, seed: int | None = None, trace: list[dict] | None = None,
) -> dict:
    """Offer one grid step of charge at a time, optionally recording states for replay."""
    model = BatteryModel.from_problem(problem)
    origin, destination, initial_levels = _search_inputs(problem, max_stops, seed, model)
    units = model.levels_per_percent
    arrival_levels = ARRIVAL_RESERVE_PERCENT * units
    charging_reserve = model.charge_arrival_reserve_percent * units
    stations, outgoing = _read_graph(problem, seed, model)
    time_costs = _time_costs(stations, outgoing, model)
    ticks_per_second, drive_ticks, wait_ticks, charge_ticks = time_costs
    prefixes = _charge_prefixes(stations, charge_ticks, model)
    estimate = _remaining_time_estimate(outgoing, destination, drive_ticks, charge_ticks[VEHICLE.power_limit_kw], arrival_levels)

    start = _IncrementalState(origin, initial_levels, max_stops)
    start_cost = (0, 0)
    unreachable_cost = (math.inf, 0)
    costs = {start: start_cost}
    parents = {}
    closed = set()
    order = count()
    queue = [((estimate(start), 0), next(order), start, start_cost)]
    goal = None
    expanded = candidates = 0
    pushes = 1

    def offer(target, candidate, previous, leg):
        nonlocal candidates, pushes
        candidates += 1
        if target not in closed and candidate < costs.get(target, unreachable_cost):
            costs[target] = candidate
            parents[target] = (previous, leg)
            elapsed, visits = candidate
            remaining = estimate(target)
            priority = (remaining, 0) if remaining == math.inf else (elapsed + remaining, visits)
            pushes += 1
            heappush(queue, (priority, next(order), target, candidate))

    while queue:
        queue_priority, _, state, cost = heappop(queue)
        if state in closed or cost != costs[state]:
            continue
        closed.add(state)
        if trace is not None:
            trace.append(_incremental_trace_row(state, parents.get(state), cost, queue_priority[0], destination,
                                                stations, prefixes, ticks_per_second, model, arrival_levels))
        if state.node == destination:
            if state.soc_percent >= arrival_levels:
                goal = state
                break
            continue

        expanded += 1
        elapsed, visits = cost
        for leg in outgoing[state.node]:
            remaining = state.soc_percent - leg.used_percent
            reserve = arrival_levels if leg.target == destination else 0
            if remaining >= reserve:
                target = _IncrementalState(leg.target, remaining, state.stops_left)
                offer(target, (elapsed + drive_ticks[leg.drive_seconds], visits), state, leg)

        station = stations.get(state.node)
        may_start = state.stops_left != 0 and (state.soc_percent >= charging_reserve or state is start)
        if station is not None and state.soc_percent < 100 * units and (state.plugged or may_start):
            new_visit = not state.plugged
            stops_left = state.stops_left
            waiting_time = wait_ticks[station.wait_seconds] if new_visit else 0
            if new_visit and stops_left is not None:
                stops_left -= 1
            target = _IncrementalState(state.node, state.soc_percent + 1, stops_left, plugged=True)
            prefix = prefixes[station.power_kw]
            time_after_charge = elapsed + waiting_time + prefix[target.soc_percent] - prefix[state.soc_percent]
            offer(target, (time_after_charge, visits + new_visit), state, None)

    steps = _incremental_itinerary(goal, parents, stations, prefixes, ticks_per_second, model) if goal is not None else []
    return _search_result(origin, destination, model.percent(initial_levels), max_stops, seed, stations, outgoing,
                          model=model, candidates=candidates, pushes=pushes, expanded=expanded, goal=goal, cost=costs.get(goal), steps=steps, time_costs=time_costs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph", type=Path, help="JSON file with origin, destination, stations, and legs")
    parser.add_argument("--max-stops", type=int, help="Limit the number of charging visits")
    parser.add_argument("--seed", type=int, choices=SEEDS, help="Replace graph waits with the site's seeded waits")
    parser.add_argument("--charge-arrival-reserve", type=int, help="Minimum SOC at the start of a positive charging visit")
    parser.add_argument("--soc-step", choices=SOC_GRID_UNITS, type=float, help="Grid spacing in percentage points")
    parser.add_argument("--charging-curve", choices=("constant", "taper-sensitivity"))
    parser.add_argument("--algorithm", choices=(*ALGORITHMS, "incremental-astar"), default="dijkstra",
                        help="Select an algorithm")
    args = parser.parse_args()
    try:
        problem = json.loads(args.graph.read_text(encoding="utf-8-sig"))
        overrides = {"chargeArrivalReservePercent": args.charge_arrival_reserve, "socStepPercent": args.soc_step,
                     "chargingCurve": args.charging_curve}
        if any(value is not None for value in overrides.values()):
            problem["batteryModel"] = {**problem.get("batteryModel", {}),
                                       **{key: value for key, value in overrides.items() if value is not None}}
        if args.algorithm == "incremental-astar":
            result = optimize_incremental(problem, max_stops=args.max_stops, seed=args.seed)
        else:
            result = optimize(problem, max_stops=args.max_stops, seed=args.seed, algorithm=args.algorithm)
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(f"could not use graph input: {error}")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Find fastest and cheapest EV itineraries on the same road-leg graph."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from heapq import heappop, heappush
from itertools import count

from multi_stop_optimizer import (
    ARRIVAL_RESERVE_PERCENT,
    KWH_PER_PERCENT,
    VEHICLE,
    RoadLeg,
    _node,
    _number,
    _read_graph,
    _reverse_distances,
    _time_costs,
)
from route_engine import SEEDS


# One unit is the cost of charging one percent at 0.1 won per kWh.
_WON_PER_PRICE_UNIT = Fraction(str(VEHICLE.battery_kwh)) / 1_000


@dataclass(frozen=True, slots=True)
class _Charger:
    charger_id: str
    rated_power_kw: float
    power_kw: float
    wait_seconds: int
    price_tenths_per_kwh: int


@dataclass(frozen=True, slots=True)
class _Charge:
    charger: _Charger
    charging_ticks: int
    waiting_ticks: int
    price: int


@dataclass(slots=True, eq=False)
class _Label:
    node: str
    soc: int
    time: int
    price: int
    stops: int
    previous: _Label | None = None
    leg: RoadLeg | None = None
    charge: _Charge | None = None
    active: bool = True


def _charger_choices(options, charge_ticks, wait_ticks):
    choices = [()]
    for percent in range(1, 101):
        actions = [
            _Charge(charger, percent * charge_ticks[charger.power_kw], wait_ticks[charger.wait_seconds],
                    percent * charger.price_tenths_per_kwh)
            for charger in options
        ]
        actions.sort(key=lambda action: (action.charging_ticks + action.waiting_ticks, action.price))
        frontier = []
        for action in actions:
            if not frontier or action.price < frontier[-1].price:
                frontier.append(action)
        choices.append(tuple(frontier))
    return choices


def _remaining_costs(outgoing, destination, drive_ticks, fastest_charge_ticks, cheapest_charge_price):
    incoming = defaultdict(list)
    for source, legs in outgoing.items():
        for leg in legs:
            incoming[leg.target].append((source, leg))
    drive = _reverse_distances(incoming, destination, lambda leg: drive_ticks[leg.drive_seconds])
    energy = _reverse_distances(incoming, destination, lambda leg: leg.used_percent)
    bounds = {}
    for node, travel_time in drive.items():
        required_charge = energy[node] + ARRIVAL_RESERVE_PERCENT
        bounds[node] = tuple(
            (travel_time + deficit * fastest_charge_ticks, deficit * cheapest_charge_price)
            for deficit in (max(0, required_charge - soc) for soc in range(101))
        )
    return bounds


def _search(start, destination, outgoing, drive_ticks, choices, bounds, *, price_first, deadline=None):
    best = {}
    frontiers = {}
    queue = []
    order = count()
    expanded = 0

    def key(label):
        if price_first:
            return label.price, label.time, label.stops
        return label.time, label.stops, label.price

    def offer(label):
        time_bound, price_bound = bounds[label.node][label.soc]
        minimum_arrival = label.time + time_bound
        if deadline is not None and minimum_arrival > deadline:
            return
        state = label.node, label.soc
        label_key = key(label)
        if deadline is None:
            existing = best.get(state)
            if existing is not None:
                if key(existing) <= label_key:
                    return
                existing.active = False
            best[state] = label
        else:
            # A cheaper partial path cannot displace a faster one needed to meet the deadline.
            frontier = frontiers.setdefault(state, [])
            if any(existing.time <= label.time and key(existing) <= label_key for existing in frontier):
                return
            kept = []
            for existing in frontier:
                if label.time <= existing.time and label_key <= key(existing):
                    existing.active = False
                else:
                    kept.append(existing)
            kept.append(label)
            frontiers[state] = kept

        minimum_price = label.price + price_bound
        priority = ((minimum_price, minimum_arrival, label.stops) if price_first
                    else (minimum_arrival, label.stops, minimum_price))
        heappush(queue, (priority, next(order), label))

    if start.node not in bounds:
        return None, expanded
    offer(start)
    while queue:
        _, _, label = heappop(queue)
        if not label.active:
            continue
        if label.node == destination:
            if label.soc >= ARRIVAL_RESERVE_PERCENT:
                return label, expanded
            continue
        expanded += 1
        options = choices.get(label.node)
        for leg in outgoing.get(label.node, ()):
            if leg.target not in bounds:
                continue
            reserve = ARRIVAL_RESERVE_PERCENT if leg.target == destination else 0
            needed_percent = leg.used_percent + reserve
            time_after_drive = label.time + drive_ticks[leg.drive_seconds]
            if label.soc >= needed_percent:
                offer(_Label(leg.target, label.soc - leg.used_percent, time_after_drive,
                             label.price, label.stops, label, leg))
            if options is None:
                continue
            for departure_soc in range(max(label.soc + 1, needed_percent), 101):
                actions = options[departure_soc - label.soc]
                if deadline is None:
                    # These choices reach the same state with the same stop count.
                    actions = actions[-1:] if price_first else actions[:1]
                for charge in actions:
                    offer(_Label(leg.target, departure_soc - leg.used_percent,
                                 time_after_drive + charge.waiting_ticks + charge.charging_ticks,
                                 label.price + charge.price, label.stops + 1, label, leg, charge))
    return None, expanded


def _cost_won(units):
    return round(float(units * _WON_PER_PRICE_UNIT), 4)


def _route(goal, stations, ticks_per_second):
    if goal is None:
        return None
    steps = []
    drive_seconds = 0
    charge_ticks = 0
    wait_seconds = 0
    distance_km = 0
    label = goal
    while label.previous is not None:
        earlier = label.previous
        leg = label.leg
        departure_soc = label.soc + leg.used_percent
        charge_info = None
        if label.charge is not None:
            station = stations[earlier.node]
            charge = label.charge
            charger = charge.charger
            charge_info = {
                "name": station.name,
                "stationId": station.station_id,
                "chargerId": charger.charger_id,
                "ratedPowerKw": charger.rated_power_kw,
                "effectivePowerKw": charger.power_kw,
                "priceWonPerKwh": charger.price_tenths_per_kwh / 10,
                "costWon": _cost_won(charge.price),
                "energyKwh": round((departure_soc - earlier.soc) * KWH_PER_PERCENT, 3),
                "waitSeconds": charger.wait_seconds,
                "chargeSeconds": round(charge.charging_ticks / ticks_per_second, 2),
            }
            charge_ticks += charge.charging_ticks
            wait_seconds += charger.wait_seconds
        drive_seconds += leg.drive_seconds
        distance_km += leg.distance_km
        steps.append({
            "from": earlier.node,
            "to": label.node,
            "distanceKm": leg.distance_km,
            "driveSeconds": leg.drive_seconds,
            "startSocPercent": earlier.soc,
            "departureSocPercent": departure_soc,
            "arrivalSocPercent": label.soc,
            "charge": charge_info,
        })
        label = earlier
    return {
        "available": True,
        "origin": label.node,
        "destination": goal.node,
        "totalSeconds": round(goal.time / ticks_per_second, 2),
        "driveSeconds": round(drive_seconds, 2),
        "waitSeconds": wait_seconds,
        "chargeSeconds": round(charge_ticks / ticks_per_second, 2),
        "totalCostWon": _cost_won(goal.price),
        "totalDistanceKm": round(distance_km, 3),
        "chargingStops": goal.stops,
        "arrivalSocPercent": goal.soc,
        "steps": list(reversed(steps)),
    }


def optimize_tradeoffs(problem: dict, chargers: dict, *, seed: int | None = None,
                      time_allowance_seconds: int | float = 300) -> dict:
    """Find fastest, cheapest, and cheapest within a delay of the fastest plan."""
    if seed is not None and (type(seed) is not int or seed not in SEEDS):
        raise ValueError("seed must be an integer from 1 through 10")
    initial_soc = problem.get("initialSocPercent", 13)
    if type(initial_soc) is not int or not 0 <= initial_soc <= 100:
        raise ValueError("initialSocPercent must be an integer from 0 through 100")
    allowance = _number(time_allowance_seconds, "time allowance")
    origin = _node(problem["origin"], "origin")
    destination = _node(problem["destination"], "destination")
    stations, outgoing = _read_graph(problem, None)
    station_options = {}
    for node, station in stations.items():
        options = chargers.get(station.station_id)
        if not options:
            raise ValueError(f"No tariff and charger data for station {station.station_id}")
        station_options[node] = tuple(
            _Charger(charger.charger_id, charger.rated_power_kw, VEHICLE.charge_power_kw(charger.rated_power_kw),
                     charger.wait_seconds(seed), charger.price_tenths_per_kwh)
            for charger in options
        )
    all_options = {
        (node, option.charger_id): option for node, options in station_options.items() for option in options
    }
    ticks_per_second, drive_ticks, wait_ticks, charge_ticks = _time_costs(all_options, outgoing)
    choices = {
        node: _charger_choices(options, charge_ticks, wait_ticks) for node, options in station_options.items()
    }
    minimum_price = min((option.price_tenths_per_kwh for option in all_options.values()), default=0)
    bounds = _remaining_costs(outgoing, destination, drive_ticks, charge_ticks[VEHICLE.power_limit_kw], minimum_price)
    start = _Label(origin, initial_soc, 0, 0, 0)
    graph = start, destination, outgoing, drive_ticks, choices, bounds
    fastest, fastest_expanded = _search(*graph, price_first=False)
    cheapest = within = None
    cheapest_expanded = within_expanded = 0
    if fastest is not None:
        cheapest, cheapest_expanded = _search(*graph, price_first=True)
        deadline = fastest.time + int(Fraction(str(allowance)) * ticks_per_second)
        if cheapest.time <= deadline:
            within = cheapest
        else:
            within, within_expanded = _search(*graph, price_first=True, deadline=deadline)
    return {
        "fastest": _route(fastest, stations, ticks_per_second),
        "cheapest": _route(cheapest, stations, ticks_per_second),
        "withinAllowance": _route(within, stations, ticks_per_second),
        "expandedStates": {"fastest": fastest_expanded, "cheapest": cheapest_expanded,
                           "withinAllowance": within_expanded},
    }

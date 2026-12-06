"""Route a passenger EV on the local OSM graph with at most one charge stop."""

from __future__ import annotations

import csv
import hashlib
import math
import sqlite3
from collections import defaultdict
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass, replace
from functools import lru_cache
from heapq import heappop, heappush
from itertools import count
from pathlib import Path
from time import perf_counter_ns
from typing import Literal

from charging_price_data import (
    TARIFF_AS_OF,
    TARIFF_OPERATOR,
    TARIFF_PAYMENT_PROFILE,
    TARIFF_SOURCE_URL,
    tariff_tenths_per_kwh,
)
from road_profiles import MOTORWAY_CLASSES, NON_MOTORWAY_TIME_FACTOR, ROAD_PROFILES, TollIndex


EARTH_M = 6_371_008.8
METRES_PER_DEGREE = math.pi * EARTH_M / 180
ENERGY_PER_M = 0.18 / 1_000
RESERVE = 0.05
POWER_LIMIT_KW = 150
SPEED_LIMIT_KPH = 120
SEEDS = tuple(range(1, 11))
QUEUE_UPDATE_INTERVAL_SECONDS = 120
CHARGING_TARIFF = {
    "operator": TARIFF_OPERATOR,
    "paymentProfile": TARIFF_PAYMENT_PROFILE,
    "asOf": TARIFF_AS_OF,
    "sourceUrl": TARIFF_SOURCE_URL,
}
ALGORITHM_OBJECTIVES = {"algorithms": "time", "costAlgorithms": "cost"}
MAX_CANDIDATES = 12
SNAP_RADIUS_M = 600
DRIVING_SNAP_RADIUS_M = 2
MAX_ROUTE_EXPANSIONS = 115_000
MAX_PLAN_EXPANSIONS = 620_000
PUBLIC_ACCESS = {"", "yes", "designated", "permissive", "official", "public"}
LOCAL_ROADS = ("primary", "secondary", "tertiary", "residential", "living_street", "unclassified", "road", "service")


@dataclass(frozen=True)
class VehicleProfile:
    name: str
    battery_kwh: float | None
    energy_per_m: float
    power_limit_kw: float

    def charge_power_kw(self, station_power_kw: float) -> float:
        return min(self.power_limit_kw, station_power_kw)


VEHICLE_PROFILES = {
    # Use the published 10–80% charging interval to approximate the average power.
    "ray-ev": VehicleProfile("레이 EV", 35.2, 1 / (5.1 * 1_000), 37),
    "custom": VehicleProfile("직접 설정", None, ENERGY_PER_M, POWER_LIMIT_KW),
}


def wait_seconds(seed: int | None, station_id: str, *,
                 wait_overrides: Mapping[str, int] | None = None, queue_epoch: int = 0) -> int:
    """Return a manual override or the station's wait for the given simulated epoch."""
    if wait_overrides is not None and station_id in wait_overrides:
        return wait_overrides[station_id]
    if seed is None:
        return 0
    # Preserve the original seeded experiment at epoch zero. Each later
    # snapshot is an independent draw shared across routes and algorithms.
    key = f"ev-wait-v2:{seed}:{queue_epoch}:{station_id}" if queue_epoch else f"ev-wait-v1:{seed}:{station_id}"
    digest = hashlib.sha256(key.encode()).digest()
    sample = int.from_bytes(digest[:8], "big")
    return 0 if sample % 10 < 4 else (3 + (sample // 10) % 28) * 60


def aerial_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    a_lat, a_lon = a
    b_lat, b_lon = b
    d_lat = math.radians(b_lat - a_lat)
    d_lon = math.radians(b_lon - a_lon)
    term = math.sin(d_lat / 2) ** 2 + math.sin(d_lon / 2) ** 2 * math.cos(math.radians(a_lat)) * math.cos(math.radians(b_lat))
    return 2 * EARTH_M * math.asin(math.sqrt(min(1, term)))


def point_on_segment(point, a, b):
    lon_scale = METRES_PER_DEGREE * math.cos(math.radians(point[0]))
    x = (a[1] - point[1]) * lon_scale
    y = (a[0] - point[0]) * METRES_PER_DEGREE
    dx = (b[1] - a[1]) * lon_scale
    dy = (b[0] - a[0]) * METRES_PER_DEGREE
    size = dx * dx + dy * dy
    fraction = max(0.0, min(1.0, -(x * dx + y * dy) / size)) if size else 0.0
    snapped = (a[0] + fraction * (b[0] - a[0]), a[1] + fraction * (b[1] - a[1]))
    return fraction, snapped, math.hypot(x + fraction * dx, y + fraction * dy)


@dataclass(frozen=True)
class Arc:
    node: int
    segment: int
    way: int
    metres: float
    seconds: float
    point: tuple[float, float]
    motorway: bool = False
    tolled: bool = False


@dataclass(frozen=True)
class Anchor:
    segment: int
    way: int
    u: int
    v: int
    fraction: float
    length_m: float
    forward_seconds: float
    backward_seconds: float
    point: tuple[float, float]
    u_point: tuple[float, float]
    v_point: tuple[float, float]
    enter_u: bool
    enter_v: bool
    exit_u: bool
    exit_v: bool
    turnaround: bool = False
    motorway: bool = False
    forward_tolled: bool = False
    backward_tolled: bool = False

    def endpoint(self, use_u: bool, *, leaving: bool) -> Arc:
        fraction = self.fraction if use_u else 1 - self.fraction
        forward = use_u != leaving
        full_seconds = self.forward_seconds if forward else self.backward_seconds
        distance = self.length_m * fraction
        return Arc(
            self.u if use_u else self.v,
            self.segment if distance > 0.001 else 0,
            self.way if distance > 0.001 else 0,
            distance,
            full_seconds * fraction,
            self.u_point if use_u else self.v_point,
            self.motorway,
            self.forward_tolled if forward else self.backward_tolled,
        )

    def departure_arcs(self, entry_side: int | None = None):
        if self.exit_u and (entry_side != self.u or self.turnaround):
            yield self.endpoint(True, leaving=True)
        if self.exit_v and (entry_side != self.v or self.turnaround):
            yield self.endpoint(False, leaving=True)

    def arrival_arcs(self, entry_side: int | None = None):
        if self.enter_u and entry_side in {None, self.u}:
            yield self.endpoint(True, leaving=False)
        if self.enter_v and entry_side in {None, self.v}:
            yield self.endpoint(False, leaving=False)


@dataclass(frozen=True)
class DrivingLeg:
    metres: float
    seconds: float
    geometry: tuple[tuple[float, float], ...]
    entry_side: int
    motorway_metres: float = 0.0
    tolled_metres: float = 0.0


@dataclass(frozen=True, slots=True)
class RoadLabel:
    metres: float
    seconds: float
    arc: Arc
    parent: RoadLabel | None


@dataclass(frozen=True)
class DrivingOption:
    first: DrivingLeg
    last: DrivingLeg | None = None
    station: dict | None = None
    charge_kwh: float = 0
    charge_seconds: float = 0

    @property
    def metres(self) -> float:
        return self.first.metres + (self.last.metres if self.last else 0)

    @property
    def seconds(self) -> float:
        return self.first.seconds + (self.last.seconds if self.last else 0)

    @property
    def price_won_per_kwh(self) -> float:
        return tariff_tenths_per_kwh(self.station["powerKw"]) / 10 if self.station else 0.0

    @property
    def cost_won(self) -> float:
        return self.charge_kwh * self.price_won_per_kwh


@dataclass(frozen=True)
class DrivingPlan:
    origin: Anchor
    destination: Anchor
    options: tuple[DrivingOption, ...]
    candidate_count: int
    truncated: bool


def select_charging_strategies(plan: DrivingPlan, seed: int | None, *,
                               wait_overrides: Mapping[str, int] | None = None, queue_epoch: int = 0):
    nearest = min(plan.options, default=None, key=lambda option: (option.first.metres, option.seconds))

    def total_seconds(option):
        wait = (wait_seconds(seed, option.station["id"], wait_overrides=wait_overrides, queue_epoch=queue_epoch)
                if option.station else 0)
        return option.seconds + option.charge_seconds + wait

    fastest = min(plan.options, default=None, key=total_seconds)
    return nearest, fastest


@dataclass(frozen=True)
class CandidateEdge:
    target: int
    seconds: float
    completed_option: DrivingOption | None = None
    cost_won: float = 0.0


@dataclass(frozen=True)
class CandidateState:
    remaining_seconds: float
    edges: tuple[CandidateEdge, ...] = ()
    astar_remaining_seconds: float = 0.0
    remaining_cost_won: float = 0.0


def build_candidate_graph(
    plan: DrivingPlan, seed: int, *, wait_overrides: Mapping[str, int] | None = None, queue_epoch: int = 0,
) -> tuple[CandidateState, ...]:
    """Use cached OSM paths to share feasible drive, charge and drive transitions."""
    origin = 0
    destination = 1
    states = [CandidateState(0), CandidateState(0)]
    departures = []
    lowest_tariff = min((option.price_won_per_kwh for option in plan.options if option.station), default=0)
    for option in plan.options:
        if option.station is None:
            departures.append(CandidateEdge(destination, option.first.seconds, option))
            continue

        # Options differ in actual road legs, arrival energy or permitted station entry side.
        assert option.last is not None
        station_arrival = len(states)
        charged = station_arrival + 1
        heuristic = aerial_m(option.first.geometry[-1], plan.destination.point) * 3.6 / SPEED_LIMIT_KPH
        # Snapped geometry can round differently from the stored drive time.
        astar_heuristic = min(heuristic, option.last.seconds)
        departures.append(CandidateEdge(station_arrival, option.first.seconds))
        wait = wait_seconds(seed, option.station["id"], wait_overrides=wait_overrides, queue_epoch=queue_epoch)
        charging_time = wait + option.charge_seconds
        # Every branch has one fixed charge amount, so pricing it at the cheapest rate
        # among candidates never overestimates its remaining charging cost.
        states.append(CandidateState(heuristic, (CandidateEdge(charged, charging_time, cost_won=option.cost_won),),
                                     astar_heuristic, option.charge_kwh * lowest_tariff))
        states.append(CandidateState(heuristic, (CandidateEdge(destination, option.last.seconds, option),),
                                     astar_heuristic))
    origin_heuristic = aerial_m(plan.origin.point, plan.destination.point) * 3.6 / SPEED_LIMIT_KPH
    first_edge_bound = min(
        (edge.seconds + states[edge.target].astar_remaining_seconds for edge in departures),
        default=origin_heuristic,
    )
    states[origin] = CandidateState(
        origin_heuristic, tuple(departures), min(origin_heuristic, first_edge_bound),
        min((states[edge.target].remaining_cost_won for edge in departures), default=0),
    )
    return tuple(states)


def search_candidate_graph(
    states: tuple[CandidateState, ...], *, algorithm: Literal["dijkstra", "astar", "greedy"],
    objective: Literal["time", "cost"] = "time",
) -> tuple[DrivingOption | None, int, float]:
    """Search time first, or charging cost with total time as the tie-break."""
    def rank(elapsed: float, cost: float) -> tuple[float, float]:
        return (cost, elapsed) if objective == "cost" else (elapsed, 0.0)

    def priority(state: int, elapsed: float, cost: float) -> tuple[float, float]:
        current = states[state]
        if algorithm == "astar":
            return rank(elapsed + current.astar_remaining_seconds, cost + current.remaining_cost_won)
        if algorithm == "greedy":
            return rank(current.remaining_seconds, current.remaining_cost_won)
        return rank(elapsed, cost)

    started = perf_counter_ns()
    origin = 0
    destination = 1
    order = count()
    queue = [(priority(origin, 0.0, 0.0), next(order), origin, 0.0, 0.0)]
    best = {origin: (0.0, 0.0)}
    last_edges: dict[int, CandidateEdge] = {}
    closed: set[int] = set()
    expanded = 0
    selected = None
    while queue:
        _, _, state, elapsed, cost = heappop(queue)
        if state in closed or rank(elapsed, cost) != best[state]:
            continue
        if state == destination:
            selected = last_edges[destination].completed_option
            break

        closed.add(state)
        expanded += 1
        for edge in states[state].edges:
            total = elapsed + edge.seconds
            total_cost = cost + edge.cost_won
            label = rank(total, total_cost)
            if edge.target in closed or label >= best.get(edge.target, (math.inf, math.inf)):
                continue
            best[edge.target] = label
            last_edges[edge.target] = edge
            heappush(queue, (priority(edge.target, total, total_cost), next(order), edge.target, total, total_cost))

    return selected, expanded, round((perf_counter_ns() - started) / 1_000_000, 3)


def compare_algorithms(graph: tuple[CandidateState, ...], *, objective: Literal["time", "cost"] = "time"):
    for key in ("dijkstra", "astar", "greedy"):
        option, expanded, milliseconds = search_candidate_graph(graph, algorithm=key, objective=objective)
        yield key, option, expanded, milliseconds


class RoadGraph:
    def __init__(self, connection: sqlite3.Connection, *, road_profile: str = "min-time",
                 toll_index: TollIndex | None = None):
        if road_profile not in ROAD_PROFILES:
            raise ValueError(f"Unknown road profile {road_profile!r}")
        if road_profile == "toll-free" and toll_index is None:
            raise ValueError("The toll-free road profile requires OSM toll data")
        self.connection = connection
        self.toll_index = toll_index
        self.avoid_tolls = road_profile == "toll-free"
        self.local_time_factor = NON_MOTORWAY_TIME_FACTOR if road_profile == "motorway-preferred" else 1
        connection.execute("PRAGMA cache_size=-65536")
        self.adjacent = lru_cache(maxsize=210_000)(self._adjacent)
        self.turns = self._load_turns()
        self.remaining = MAX_PLAN_EXPANSIONS
        self.truncated = False

    def _adjacent(self, node: int) -> tuple[Arc, ...]:
        links = self.connection.execute("""
            SELECT n.id, s.id, s.way_id, s.length_m, s.speed_forward_kph, n.lat, n.lon, s.highway, 1
            FROM segments s JOIN nodes n ON n.id = s.v
            WHERE s.u = ? AND s.forward = 1 AND s.conditional = 0
              AND s.access_forward IN ('','yes','designated','permissive','official','public')
            UNION ALL
            SELECT n.id, s.id, s.way_id, s.length_m, s.speed_backward_kph, n.lat, n.lon, s.highway, 0
            FROM segments s JOIN nodes n ON n.id = s.u
            WHERE s.v = ? AND s.backward = 1 AND s.conditional = 0
              AND s.access_backward IN ('','yes','designated','permissive','official','public')
            """, (node, node))
        arcs = []
        for n, segment, way, metres, speed, lat, lon, highway, forward in links:
            tolled = self._is_tolled(way, node, n, forward=bool(forward))
            if self.avoid_tolls and tolled:
                continue
            arcs.append(Arc(n, segment, way, metres, metres * 3.6 / min(speed, SPEED_LIMIT_KPH), (lat, lon),
                            highway in MOTORWAY_CLASSES, tolled))
        return tuple(arcs)

    def _is_tolled(self, way: int, u: int, v: int, *, forward: bool) -> bool:
        return self.toll_index is not None and self.toll_index.marks_arc(way, u, v, forward=forward)

    def _apply_tolls(self, anchor: Anchor, highway: str) -> Anchor:
        forward_tolled = self._is_tolled(anchor.way, anchor.u, anchor.v, forward=True)
        backward_tolled = self._is_tolled(anchor.way, anchor.u, anchor.v, forward=False)
        forward_open = not (self.avoid_tolls and forward_tolled)
        backward_open = not (self.avoid_tolls and backward_tolled)
        return replace(anchor, motorway=highway in MOTORWAY_CLASSES,
                       forward_tolled=forward_tolled, backward_tolled=backward_tolled,
                       enter_u=anchor.enter_u and forward_open, enter_v=anchor.enter_v and backward_open,
                       exit_u=anchor.exit_u and backward_open, exit_v=anchor.exit_v and forward_open)

    def _load_turns(self):
        rows = self.connection.execute("""
            SELECT via.osm_id, r.restriction, r.except_modes, incoming.osm_id, outgoing.osm_id
            FROM restriction_members via
            CROSS JOIN turn_restrictions r
            JOIN restriction_members incoming ON incoming.relation_id = r.relation_id AND incoming.role = 'from'
            JOIN restriction_members outgoing ON outgoing.relation_id = r.relation_id AND outgoing.role = 'to'
            WHERE via.osm_type IN ('n', 'node') AND via.role = 'via'
              AND r.relation_id = via.relation_id AND r.restriction <> ''
              AND incoming.osm_type IN ('w', 'way') AND outgoing.osm_type IN ('w', 'way')
              AND NOT EXISTS (SELECT 1 FROM restriction_members other
                  WHERE other.relation_id = r.relation_id AND other.role = 'via' AND other.position <> via.position)
            """)
        exempt = {"motorcar", "motor_vehicle", "vehicle"}
        rules = defaultdict(list)
        for node, kind, modes, start, finish in rows:
            if not exempt.intersection(part.strip() for part in modes.replace(",", ";").split(";")):
                rules[node].append((kind, start, finish))
        return rules

    def turn_allowed(self, node, incoming_segment, incoming_way, outgoing_segment, outgoing_way) -> bool:
        if not incoming_segment or not outgoing_segment:
            return True
        reverses = incoming_segment == outgoing_segment
        allow_reversal = False
        for kind, start, finish in self.turns.get(node, ()):
            if incoming_way != start:
                continue
            matches = outgoing_way == finish and (not kind.endswith("u_turn") or start != finish or reverses)
            if (kind.startswith("only_") and not matches) or (kind.startswith("no_") and matches):
                return False
            allow_reversal |= kind == "only_u_turn" and matches
        return not reverses or allow_reversal

    def snap(self, point: tuple[float, float], *, toward: tuple[float, float] | None = None) -> Anchor:
        lat, lon = point
        if toward is None:
            radii = (45, 150, SNAP_RADIUS_M)
            road_filter = f"""
                AND s.layer = 0 AND s.bridge = 0 AND s.tunnel = 0
                AND s.highway IN ({','.join('?' for _ in LOCAL_ROADS)})
            """
            road_types = LOCAL_ROADS
        else:
            # A checkpoint lies on the route it came from, which can include
            # motorways, bridges and tunnels. Do not snap it to a nearby local road.
            radii = (DRIVING_SNAP_RADIUS_M,)
            road_filter = ""
            road_types = ()

        for radius in radii:
            dlat = radius / METRES_PER_DEGREE
            dlon = dlat / math.cos(math.radians(lat))
            rows = self.connection.execute(f"""
                SELECT s.id, s.way_id, s.u, s.v, s.length_m, s.speed_forward_kph, s.speed_backward_kph,
                       s.forward, s.backward, s.access_forward, s.access_backward, a.lat, a.lon, b.lat, b.lon, s.highway
                FROM segment_index i CROSS JOIN segments s
                CROSS JOIN nodes a CROSS JOIN nodes b
                WHERE i.min_lon <= ? AND i.max_lon >= ? AND i.min_lat <= ? AND i.max_lat >= ?
                  AND s.id = i.id AND a.id = s.u AND b.id = s.v AND s.conditional = 0
                  {road_filter}
                """, (lon + dlon, lon - dlon, lat + dlat, lat - dlat, *road_types))
            best = (math.inf, math.inf, 0)
            anchor = None
            for segment, way, u, v, length, f_speed, b_speed, f, b, f_access, b_access, alat, alon, blat, blon, highway in rows:
                forward = bool(f) and f_access in PUBLIC_ACCESS
                backward = bool(b) and b_access in PUBLIC_ACCESS
                if not (forward or backward):
                    continue
                a, bpoint = (alat, alon), (blat, blon)
                fraction, snapped, distance = point_on_segment(point, a, bpoint)
                if distance > radius:
                    continue
                toward_distance = endpoint_distance = 0.0
                exit_u, exit_v = backward, forward
                if toward is not None:
                    toward_fraction, _, toward_distance = point_on_segment(toward, a, bpoint)
                    if toward_distance > radius:
                        continue
                    direction = toward_fraction - fraction
                    exit_v = forward and direction > 1e-9
                    exit_u = backward and direction < -1e-9
                    if not (exit_u or exit_v):
                        continue
                    endpoint_distance = length * (toward_fraction if exit_u else 1 - toward_fraction)
                score = distance + toward_distance, endpoint_distance, segment
                if score < best:
                    candidate = self._apply_tolls(
                        Anchor(segment, way, u, v, fraction, length,
                               length * 3.6 / min(f_speed, SPEED_LIMIT_KPH),
                               length * 3.6 / min(b_speed, SPEED_LIMIT_KPH),
                               snapped, a, bpoint, forward, backward, exit_u, exit_v),
                        highway,
                    )
                    if self.avoid_tolls and not (candidate.exit_u or candidate.exit_v):
                        continue
                    best = score
                    anchor = candidate
            if anchor:
                return anchor
        if toward is not None:
            raise ValueError("현재 위치와 진행 방향이 일치하는 경로 구간을 찾지 못했습니다.")
        raise ValueError("선택한 지점에서 600m 이내 자동차 진입 도로를 찾지 못했습니다. 지도에서 인접 도로를 선택해 주세요.")

    def station_anchor(self, row: dict) -> Anchor:
        segment = int(row["segment_id"])
        data = self.connection.execute("""
            SELECT s.way_id, s.u, s.v, s.length_m, s.speed_forward_kph, s.speed_backward_kph,
                   a.lat, a.lon, b.lat, b.lon, s.highway
            FROM segments s JOIN nodes a ON a.id = s.u JOIN nodes b ON b.id = s.v WHERE s.id = ?
            """, (segment,)).fetchone()
        if data is None:
            raise ValueError("충전소 연결 CSV와 도로 그래프의 버전이 맞지 않습니다.")
        way, u, v, length, f_speed, b_speed, alat, alon, blat, blon, highway = data
        if (way, u, v) != tuple(int(row[key]) for key in ("way_id", "u", "v")):
            raise ValueError("충전소 연결 CSV와 도로 그래프의 도로 ID가 일치하지 않습니다.")
        anchor = Anchor(segment, way, u, v, float(row["fraction"]), length,
                        length * 3.6 / min(f_speed, SPEED_LIMIT_KPH), length * 3.6 / min(b_speed, SPEED_LIMIT_KPH),
                        (float(row["snap_latitude"]), float(row["snap_longitude"])), (alat, alon), (blat, blon),
                        *(row[key] == "1" for key in ("enter_from_u", "enter_from_v", "exit_to_u", "exit_to_v", "allow_turnaround")))
        return self._apply_tolls(anchor, highway)

    @staticmethod
    def same_segment(start, end, leave_side, enter_side, limit_m):
        if start.segment != end.segment:
            return None
        change = end.fraction - start.fraction
        if abs(change) < 1e-9 and leave_side is None and enter_side is None:
            return DrivingLeg(0, 0, (start.point, end.point), 0)
        along = change > 0
        entry = end.u if along else end.v
        exit_ = start.v if along else start.u
        if (enter_side and entry != enter_side) or (leave_side == exit_ and not start.turnaround):
            return None
        if not ((start.exit_v and end.enter_u) if along else (start.exit_u and end.enter_v)):
            return None
        metres = abs(change) * start.length_m
        seconds = abs(change) * (start.forward_seconds if along else start.backward_seconds)
        tolled = start.forward_tolled if along else start.backward_tolled
        return DrivingLeg(metres, seconds, (start.point, end.point), entry,
                          metres if start.motorway else 0.0, metres if tolled else 0.0) if metres <= limit_m else None

    def search(
        self, start: Anchor, end: Anchor, limit_m: float, *, nearest=False,
        leave_side=None, enter_side=None, first_feasible=False,
    ):
        departures = list(start.departure_arcs(leave_side))
        targets = {arc.node: arc for arc in end.arrival_arcs(enter_side)}
        direct = self.same_segment(start, end, leave_side, enter_side, limit_m)
        if first_feasible and direct:
            return direct
        if not departures or not targets or self.remaining <= 0:
            self.truncated |= self.remaining <= 0
            return direct

        factor = 1 if nearest else 3.6 / (SPEED_LIMIT_KPH + 1)
        # Bias the rescue search toward the destination while keeping the range check exact.
        if first_feasible:
            factor *= 2
        time_factor = self.local_time_factor
        direct_factor = 1 if start.motorway else time_factor
        best = (direct.metres if nearest else direct.seconds * direct_factor) if direct else math.inf
        best_end = None
        heap = []
        labels = {}
        serial = count()

        def arc_cost(arc: Arc):
            return arc.metres if nearest else arc.seconds * (1 if arc.motorway else time_factor)

        def offer(arc: Arc, metres, seconds, cost, parent):
            distance_to_end = aerial_m(arc.point, end.point)
            if metres + distance_to_end > limit_m + 0.1:
                return
            estimate = cost + distance_to_end * factor
            state = (arc.node, arc.segment)
            if estimate >= best:
                return
            # At one directed ingress a slower but shorter prefix may be the
            # only one that can still reach the goal on the available battery.
            # Distance-only search naturally reduces this frontier to one label.
            frontier = labels.get(state, ())
            if any(old_cost <= cost and old.metres <= metres for old_cost, old in frontier):
                return
            label = RoadLabel(metres, seconds, arc, parent)
            kept = [(old_cost, old) for old_cost, old in frontier
                    if not (cost <= old_cost and metres <= old.metres)]
            kept.append((cost, label))
            labels[state] = kept
            heappush(heap, (estimate, cost, state, next(serial), label))

        for arc in departures:
            offer(arc, arc.metres, arc.seconds, arc_cost(arc), None)

        expanded = 0
        while heap and expanded < MAX_ROUTE_EXPANSIONS and self.remaining > 0:
            estimate, cost, state, _, label = heappop(heap)
            if estimate >= best:
                break
            if not any(candidate is label for _, candidate in labels[state]):
                continue
            node, segment = state
            way = label.arc.way
            self.remaining -= 1
            expanded += 1
            tail = targets.get(node)
            if tail and self.turn_allowed(node, segment, way, tail.segment, tail.way):
                total_metres = label.metres + tail.metres
                total_seconds = label.seconds + tail.seconds
                tail_cost = cost + arc_cost(tail)
                if total_metres <= limit_m and tail_cost < best:
                    best = tail_cost
                    best_end = (label, total_metres, total_seconds, tail)
                    if first_feasible:
                        break

            for arc in self.adjacent(node):
                if self.turn_allowed(node, segment, way, arc.segment, arc.way):
                    offer(arc, label.metres + arc.metres, label.seconds + arc.seconds, cost + arc_cost(arc), label)

        self.truncated |= bool(heap and (expanded >= MAX_ROUTE_EXPANSIONS or self.remaining <= 0))
        if best_end is None:
            return direct
        label, metres, seconds, tail = best_end
        motorway_metres = tail.metres if tail.motorway else 0.0
        tolled_metres = tail.metres if tail.tolled else 0.0
        points = [end.point]
        while label is not None:
            arc = label.arc
            points.append(arc.point)
            if arc.motorway:
                motorway_metres += arc.metres
            if arc.tolled:
                tolled_metres += arc.metres
            label = label.parent
        points.append(start.point)
        points.reverse()
        geometry = tuple(point for index, point in enumerate(points) if not index or point != points[index - 1])
        return DrivingLeg(metres, seconds, geometry, tail.node, motorway_metres, tolled_metres)

class EVRouter:
    def __init__(self, data_dir):
        data = Path(data_dir)
        self.graph_path = data / "road-graph.sqlite"
        self._anchors = {}
        power_by_station = {}
        with (data / "kepco-chargers-with-coordinates.csv").open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                power = float(row["rated_power_kw"])
                if power > 0:
                    station_id = row["station_id"]
                    power_by_station[station_id] = max(power, power_by_station.get(station_id, 0))

        self.stations = []
        with (data / "station-connections.csv").open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                station_id = row["station_id"]
                if row["status"] != "matched" or station_id not in power_by_station:
                    continue
                self._anchors[station_id] = row
                self.stations.append({"id": station_id, "name": row["station_name"], "address": row["station_address"],
                                      "lat": float(row["latitude"]), "lon": float(row["longitude"]),
                                      "powerKw": power_by_station[station_id]})

    def candidates(self, origin, destination, initial_range, full_range):
        choices = []
        for station in self.stations:
            row = self._anchors[station["id"]]
            point = float(row["snap_latitude"]), float(row["snap_longitude"])
            first = aerial_m(origin, point)
            last = aerial_m(destination, point)
            if first <= initial_range and last <= full_range:
                choices.append((station, first, last))
        near = sorted(choices, key=lambda c: (c[1], c[0]["id"]))[:5]
        corridor = sorted(choices, key=lambda c: (c[1] + c[2], c[0]["id"]))[:MAX_CANDIDATES]
        power = sorted(choices, key=lambda c: (c[1] + c[2] + 24_000 / c[0]["powerKw"], c[0]["id"]))[:3]
        order = {}
        for station, _, _ in (*near, *power, *corridor):
            order[station["id"]] = station
        return list(order.values())[:MAX_CANDIDATES], len(choices) > MAX_CANDIDATES

    @lru_cache(maxsize=12)
    def _drive(self, source, target, battery, initial, *, vehicle: VehicleProfile = VEHICLE_PROFILES["custom"],
               toward: tuple[float, float] | None = None):
        reserve = battery * RESERVE
        energy_per_m = vehicle.energy_per_m
        initial_range = initial / energy_per_m
        full_range = (battery - reserve) / energy_per_m
        with closing(sqlite3.connect(self.graph_path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            graph = RoadGraph(connection)
            origin, destination = graph.snap(source, toward=toward), graph.snap(target)
            direct_range = (initial - reserve) / energy_per_m
            direct = None
            if aerial_m(origin.point, destination.point) <= direct_range:
                direct = graph.search(origin, destination, direct_range)
                if direct is None:
                    direct = graph.search(origin, destination, direct_range, nearest=True)
                if direct is None and graph.truncated:
                    direct = graph.search(origin, destination, direct_range, first_feasible=True)
            if direct:
                return DrivingPlan(origin, destination, (DrivingOption(direct),), 0, graph.truncated)

            candidates, candidate_bound = self.candidates(origin.point, destination.point, initial_range, full_range)
            options = []
            prioritize_feasible_exits = False
            for station in candidates:
                if graph.remaining <= 0:
                    graph.truncated = True
                    break
                anchor = graph.station_anchor(self._anchors[station["id"]])
                exits = {}
                for side in (anchor.u, anchor.v):
                    if (side == anchor.u and not anchor.enter_u) or (side == anchor.v and not anchor.enter_v):
                        continue
                    nearest = graph.search(origin, anchor, initial_range, nearest=True, enter_side=side)
                    if nearest is None or not tuple(anchor.departure_arcs(side)):
                        continue
                    # A parking turnaround exposes the same exit directions after either approach.
                    departure_side = None if anchor.turnaround else side
                    if departure_side not in exits:
                        last = graph.search(anchor, destination, full_range, leave_side=departure_side,
                                            first_feasible=prioritize_feasible_exits)
                        if last is None:
                            remaining = graph.remaining
                            last = graph.search(anchor, destination, full_range, nearest=True, leave_side=departure_side)
                            if (last is None and not options and not prioritize_feasible_exits
                                    and graph.remaining > 0 and remaining - graph.remaining == MAX_ROUTE_EXPANSIONS):
                                # Preserve the remaining budget for feasible exits across candidates.
                                prioritize_feasible_exits = True
                                last = graph.search(anchor, destination, full_range,
                                                    leave_side=departure_side, first_feasible=True)
                        exits[departure_side] = last
                    last = exits[departure_side]
                    if last is None:
                        continue

                    fastest = graph.search(origin, anchor, initial_range, enter_side=side) if nearest.metres <= 3_500 else None
                    variants = (nearest, fastest) if fastest and fastest.seconds < nearest.seconds - 0.01 else (nearest,)
                    for first in variants:
                        arrive_energy = max(0, initial - first.metres * energy_per_m)
                        charge_kwh = max(0, reserve + last.metres * energy_per_m - arrive_energy)
                        depart_energy = arrive_energy + charge_kwh
                        if depart_energy <= battery + 1e-8:
                            seconds = charge_kwh * 3600 / vehicle.charge_power_kw(station["powerKw"])
                            options.append(DrivingOption(first, last, station, charge_kwh, seconds))
            return DrivingPlan(origin, destination, tuple(options), len(candidates), graph.truncated or candidate_bound)

    @staticmethod
    def _summary(key, option, seed, *, wait_overrides: Mapping[str, int] | None = None, queue_epoch: int = 0):
        if option is None:
            return {"key": key, "available": False, "totalSeconds": 0,
                    "stop": None, "message": "이번 탐색 범위에서 배터리 조건을 충족하는 경로를 찾지 못했습니다."}
        station = option.station
        wait = (wait_seconds(seed, station["id"], wait_overrides=wait_overrides, queue_epoch=queue_epoch)
                if station else 0)
        stop = None
        cost = 0
        if station:
            cost = round(option.cost_won, 4)
            stop = {
                "stationId": station["id"], "name": station["name"],
                "energyKwh": round(option.charge_kwh, 2), "waitSeconds": wait,
                "priceWonPerKwh": option.price_won_per_kwh, "costWon": cost,
            }
        return {"key": key, "available": True, "totalCostWon": cost,
                "totalSeconds": round(option.seconds + wait + option.charge_seconds, 2), "stop": stop}

    @classmethod
    def _result(cls, key, option, battery, initial, seed, vehicle: VehicleProfile = VEHICLE_PROFILES["custom"], *,
                wait_overrides: Mapping[str, int] | None = None, queue_epoch: int = 0):
        summary = cls._summary(key, option, seed, wait_overrides=wait_overrides, queue_epoch=queue_epoch)
        if option is None:
            return {**summary, "geometry": [], "driveSeconds": 0, "waitSeconds": 0,
                    "chargeSeconds": 0, "distanceMeters": 0, "arrivalSocPercent": None}

        geometry = list(option.first.geometry)
        if option.last:
            geometry.extend(option.last.geometry[1:] if option.last.geometry[0] == geometry[-1] else option.last.geometry)
        station = option.station
        stop = summary["stop"]
        if station:
            assert stop is not None
            arrive_energy = max(0, initial - option.first.metres * vehicle.energy_per_m)
            stop.update(lat=station["lat"], lon=station["lon"], powerKw=station["powerKw"],
                        effectivePowerKw=vehicle.charge_power_kw(station["powerKw"]),
                        entrySide=option.first.entry_side,
                        arrivalSocLowerBoundPercent=math.floor(arrive_energy / battery * 100 * 10000) / 10000,
                        approachPointCount=len(option.first.geometry), approachSeconds=round(option.first.seconds, 2),
                        arrivalSocPercent=round(arrive_energy / battery * 100, 2),
                        departureSocPercent=round((arrive_energy + option.charge_kwh) / battery * 100, 2))
        arrival_energy = initial + option.charge_kwh - option.metres * vehicle.energy_per_m
        return {**summary, "geometry": geometry, "driveSeconds": round(option.seconds, 2),
                "waitSeconds": stop["waitSeconds"] if stop else 0, "chargeSeconds": round(option.charge_seconds, 2),
                "distanceMeters": round(option.metres, 2),
                "arrivalSocPercent": round(arrival_energy / battery * 100, 2)}

    @staticmethod
    def _trip_inputs(origin, destination, battery_kwh, soc_percent, vehicle: VehicleProfile = VEHICLE_PROFILES["custom"]):
        battery = float(battery_kwh) if vehicle.battery_kwh is None else vehicle.battery_kwh
        initial = battery * float(soc_percent) / 100
        source = float(origin["lat"]), float(origin["lon"])
        target = float(destination["lat"]), float(destination["lon"])
        if not all(math.isfinite(value) for value in (*source, *target, battery, initial)) or battery <= 0 or not 0 <= initial <= battery:
            raise ValueError("배터리 용량과 잔량, 좌표를 확인해 주세요.")
        if not all(32 <= lat <= 40 and 124 <= lon <= 133 for lat, lon in (source, target)):
            raise ValueError("대한민국 도로망 안에서 출발지와 도착지를 선택해 주세요.")
        return source, target, battery, initial

    def route(self, origin, destination, battery_kwh, soc_percent, seed, *,
              vehicle: VehicleProfile = VEHICLE_PROFILES["custom"], wait_overrides: Mapping[str, int] | None = None,
              toward: tuple[float, float] | None = None, queue_epoch: int = 0):
        source, target, battery, initial = self._trip_inputs(origin, destination, battery_kwh, soc_percent, vehicle)
        plan = (self._drive(source, target, battery, initial, vehicle=vehicle) if toward is None
                else self._drive(source, target, battery, initial, vehicle=vehicle, toward=toward))
        nearest, fastest = select_charging_strategies(plan, seed, wait_overrides=wait_overrides, queue_epoch=queue_epoch)
        graph = build_candidate_graph(plan, seed, wait_overrides=wait_overrides, queue_epoch=queue_epoch)
        comparisons = {}
        for field, objective in ALGORITHM_OBJECTIVES.items():
            comparisons[field] = []
            for key, option, expanded, milliseconds in compare_algorithms(graph, objective=objective):
                result = self._result(key, option, battery, initial, seed, vehicle,
                                      wait_overrides=wait_overrides, queue_epoch=queue_epoch)
                result.update(expandedStates=expanded, searchMs=milliseconds)
                comparisons[field].append(result)
        return {"routes": [self._result(key, option, battery, initial, seed, vehicle,
                                        wait_overrides=wait_overrides, queue_epoch=queue_epoch)
                           for key, option in (("nearest", nearest), ("fastest", fastest))],
                **comparisons,
                "candidateCount": plan.candidate_count, "searchLimited": plan.truncated,
                "tariff": CHARGING_TARIFF, "queueEpoch": queue_epoch,
                "originSnap": {"lat": plan.origin.point[0], "lon": plan.origin.point[1],
                               "distanceMeters": round(aerial_m(source, plan.origin.point), 1)},
                "destinationSnap": {"lat": plan.destination.point[0], "lon": plan.destination.point[1],
                                    "distanceMeters": round(aerial_m(target, plan.destination.point), 1)}}

    def route_batch(self, origin, destination, battery_kwh, soc_percent, *, vehicle: VehicleProfile = VEHICLE_PROFILES["custom"]):
        trip = self._trip_inputs(origin, destination, battery_kwh, soc_percent, vehicle)
        plan = self._drive(*trip, vehicle=vehicle)
        results = []
        for seed in SEEDS:
            graph = build_candidate_graph(plan, seed)
            results.append({"seed": seed, **{
                field: [self._summary(key, option, seed) for key, option, _, _ in compare_algorithms(graph, objective=objective)]
                for field, objective in ALGORITHM_OBJECTIVES.items()
            }})
        return {"results": results, "candidateCount": plan.candidate_count, "searchLimited": plan.truncated,
                "tariff": CHARGING_TARIFF}

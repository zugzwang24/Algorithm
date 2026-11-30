"""Find charging-station access points on the SQLite automobile graph."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from functools import lru_cache
from heapq import heappop, heappush
import math
from pathlib import Path
import sqlite3
import tempfile
from typing import Iterable
import unicodedata


REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data" / "ev" / "processed"
METRES_PER_DEGREE = math.pi * 6_371_008.8 / 180
MAX_NEIGHBOURS = 150
MAX_NETWORK_SEARCH_M = 600
MIN_LOCAL_NETWORK_M = 60
CHECK_CANDIDATES = 16
REPORTED_CANDIDATES = 8
PUBLIC_HIGHWAYS = frozenset({
    "living_street", "residential", "unclassified", "road",
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link",
})
THROUGH_HIGHWAYS = frozenset({"motorway", "trunk", "primary", "secondary", "tertiary"})
ATTACHABLE_HIGHWAYS = (PUBLIC_HIGHWAYS | {"service"}) - {
    "motorway", "motorway_link", "trunk", "trunk_link",
}
MAIN_CARRIAGEWAYS = frozenset({"motorway", "trunk"})
UNRESTRICTED_ACCESS = frozenset({"", "yes", "public", "permissive", "designated", "official"})
EXPLICIT_PUBLIC_ACCESS = UNRESTRICTED_ACCESS - {""}
CONDITIONAL_ACCESS = frozenset({"customers", "destination"})
RESTRICTED_SITE_WORDS = ("아파트", "입주민", "비공용", "오피스텔", "관용", "apt")
PUBLIC_SITE_WORDS = ("공용", "공영", "공공주차장", "주민센터", "행정복지센터")
REST_AREA_WORDS = ("휴게소", "졸음쉼터")

CONNECTION_FIELDS = (
    "station_id", "station_name", "station_address", "usage", "latitude", "longitude",
    "charger_count", "status", "method", "reason", "segment_id", "way_id", "u", "v",
    "fraction", "snap_latitude", "snap_longitude", "distance_m", "forward", "backward",
    "enter_from_u", "enter_from_v", "exit_to_u", "exit_to_v", "allow_turnaround",
    "highway", "service", "access", "poi_type", "poi_id",
)
CANDIDATE_FIELDS = CONNECTION_FIELDS + ("candidate_rank", "segment_forward", "segment_backward")


@dataclass(frozen=True)
class Station:
    id: str
    name: str
    address: str
    latitude: float
    longitude: float
    charger_count: int
    usage: str = "미확인"

    @property
    def search_name(self) -> str:
        return normalize_name(self.name)


@dataclass(frozen=True)
class PointOfInterest:
    osm_type: str
    osm_id: int
    latitude: float
    longitude: float
    name: str
    access: str


@dataclass(frozen=True)
class Segment:
    id: int
    way_id: int
    u: int
    v: int
    u_lon: float
    u_lat: float
    v_lon: float
    v_lat: float
    highway: str
    service: str
    access: str
    forward: bool
    backward: bool
    layer: int
    bridge: bool
    tunnel: bool
    conditional: bool


@dataclass(frozen=True)
class Candidate:
    segment: Segment
    fraction: float
    latitude: float
    longitude: float
    distance: float
    anchor_distance: float
    direct_poi: bool


@dataclass(frozen=True)
class AccessDirections:
    enter_from_u: bool = False
    enter_from_v: bool = False
    exit_to_u: bool = False
    exit_to_v: bool = False
    allow_turnaround: bool = False

    @property
    def forward(self) -> bool:
        return self.enter_from_u and (self.exit_to_v or (self.allow_turnaround and self.exit_to_u))

    @property
    def backward(self) -> bool:
        return self.enter_from_v and (self.exit_to_u or (self.allow_turnaround and self.exit_to_v))


@dataclass(frozen=True)
class Assessment:
    candidate: Candidate
    status: str
    method: str
    reason: str
    directions: AccessDirections = AccessDirections()


def normalize_name(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(char for char in value if char.isalnum())


def read_stations(charger_path: Path, usage_path: Path | None = None) -> Iterable[Station]:
    records: dict[str, tuple[str, str, float, float]] = {}
    charger_ids: dict[str, set[str]] = {}
    usages = {}
    if usage_path is not None:
        with usage_path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                station_id, usage = row["station_id"].strip(), row["usage"].strip()
                if usages.setdefault(station_id, usage) != usage:
                    raise ValueError(f"Conflicting usage for station {station_id!r}")
    with charger_path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            station_id = row["station_id"].strip()
            charger_id = row["charger_id"].strip()
            latitude = float(row["latitude"])
            longitude = float(row["longitude"])
            if not station_id or not charger_id or not (-90 < latitude < 90 and -180 <= longitude <= 180):
                raise ValueError(f"Invalid charger record for station {station_id!r}")
            record = row["station_name"], row["station_address"], latitude, longitude
            if records.setdefault(station_id, record) != record:
                raise ValueError(f"Conflicting station details for {station_id!r}")
            charger_ids.setdefault(station_id, set()).add(charger_id)
    for station_id, (name, address, latitude, longitude) in records.items():
        yield Station(station_id, name, address, latitude, longitude, len(charger_ids[station_id]), usages.get(station_id, "미확인"))


def longitude_scale(latitude: float) -> float:
    return METRES_PER_DEGREE * math.cos(math.radians(latitude))


def point_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return math.hypot((lon2 - lon1) * longitude_scale(lat1), (lat2 - lat1) * METRES_PER_DEGREE)


def bounds(latitude: float, longitude: float, radius: float) -> tuple[float, ...]:
    lat_offset = radius / METRES_PER_DEGREE
    lon_offset = radius / longitude_scale(latitude)
    return longitude - lon_offset, longitude + lon_offset, latitude - lat_offset, latitude + lat_offset


def project(segment: Segment, latitude: float, longitude: float) -> tuple[float, float, float, float]:
    lon_scale = longitude_scale(latitude)
    ux = (segment.u_lon - longitude) * lon_scale
    uy = (segment.u_lat - latitude) * METRES_PER_DEGREE
    vx = (segment.v_lon - segment.u_lon) * lon_scale
    vy = (segment.v_lat - segment.u_lat) * METRES_PER_DEGREE
    length_squared = vx * vx + vy * vy
    fraction = min(1.0, max(0.0, -(ux * vx + uy * vy) / length_squared)) if length_squared else 0.0
    return (
        fraction,
        segment.u_lat + fraction * (segment.v_lat - segment.u_lat),
        segment.u_lon + fraction * (segment.v_lon - segment.u_lon),
        math.hypot(ux + fraction * vx, uy + fraction * vy),
    )


class RoadGraph:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        self.has_pois = "charging_pois" in tables
        self.has_poi_index = "charging_poi_index" in tables
        self.has_turns = {"turn_restrictions", "restriction_members"} <= tables
        segment_columns = {row[1] for row in connection.execute("PRAGMA table_info(segments)")}
        self.conditional = "coalesce(s.conditional, 0)" if "conditional" in segment_columns else "0"
        self.has_directional_access = {"access_forward", "access_backward"} <= segment_columns

    def candidate_segments(self, station: Station, radius: float) -> Iterable[Segment]:
        query = f"""
            SELECT s.id, s.way_id, s.u, s.v, a.lon, a.lat, b.lon, b.lat,
                   s.highway, coalesce(s.service, ''), coalesce(s.access, ''),
                   s.forward, s.backward, s.layer, s.bridge, s.tunnel, {self.conditional}
            FROM segment_index idx
            CROSS JOIN segments s
            CROSS JOIN nodes a
            CROSS JOIN nodes b
            WHERE idx.max_lon >= ? AND idx.min_lon <= ? AND idx.max_lat >= ? AND idx.min_lat <= ?
              AND s.id = idx.id AND a.id = s.u AND b.id = s.v
        """
        for row in self.connection.execute(query, bounds(station.latitude, station.longitude, radius)):
            yield Segment(*row)

    def nearby_pois(self, station: Station) -> list[PointOfInterest]:
        if not self.has_pois:
            return []
        columns = "p.osm_type, p.osm_id, p.lat, p.lon, coalesce(p.name, ''), coalesce(p.access, '')"
        if self.has_poi_index:
            query = f"""SELECT {columns} FROM charging_poi_index idx JOIN charging_pois p ON p.id=idx.id
                      WHERE idx.max_lon >= ? AND idx.min_lon <= ? AND idx.max_lat >= ? AND idx.min_lat <= ?"""
        else:
            query = f"""SELECT {columns} FROM charging_pois p
                      WHERE p.lon >= ? AND p.lon <= ? AND p.lat >= ? AND p.lat <= ?"""
        return [PointOfInterest(*row) for row in self.connection.execute(
            query, bounds(station.latitude, station.longitude, 65),
        )]

    @lru_cache(maxsize=32_768)
    def adjacent(self, node: int, inbound: bool) -> tuple[tuple, ...]:
        from_u = "backward" if inbound else "forward"
        from_v = "forward" if inbound else "backward"
        columns = "s.id, s.way_id, s.highway, s.length_m"
        u_access = f"s.access_{from_u}" if self.has_directional_access else "s.access"
        v_access = f"s.access_{from_v}" if self.has_directional_access else "s.access"
        query = f"""
            SELECT {columns}, coalesce({u_access}, ''), {self.conditional}, s.v
            FROM segments s WHERE s.u=? AND s.{from_u}=1
            UNION ALL
            SELECT {columns}, coalesce({v_access}, ''), {self.conditional}, s.u
            FROM segments s WHERE s.v=? AND s.{from_v}=1
        """
        return tuple(self.connection.execute(query, (node, node)))

    @lru_cache(maxsize=32_768)
    def turn_rules(self, node: int) -> tuple[tuple[str, int, int], ...]:
        if not self.has_turns:
            return ()
        query = """
            SELECT r.restriction, r.except_modes, incoming.osm_id, outgoing.osm_id
            FROM restriction_members via
            CROSS JOIN turn_restrictions r
            JOIN restriction_members incoming ON incoming.relation_id=r.relation_id AND incoming.role='from'
            JOIN restriction_members outgoing ON outgoing.relation_id=r.relation_id AND outgoing.role='to'
            WHERE via.osm_type IN ('n', 'node') AND via.osm_id=? AND via.role='via' AND r.relation_id=via.relation_id
              AND incoming.osm_type IN ('w', 'way') AND outgoing.osm_type IN ('w', 'way') AND r.restriction<>''
              AND NOT EXISTS (
                  SELECT 1 FROM restriction_members other
                  WHERE other.relation_id=r.relation_id AND other.role='via' AND other.position<>via.position
              )
        """
        rules = []
        for kind, except_modes, from_way, to_way in self.connection.execute(query, (node,)):
            exemptions = {mode.strip() for mode in except_modes.replace(",", ";").split(";")}
            if not {"motorcar", "motor_vehicle", "vehicle"} & exemptions:
                rules.append((kind, from_way, to_way))
        return tuple(rules)

    def turn_allowed(self, node: int, incoming_way: int, outgoing_way: int) -> bool:
        for kind, from_way, to_way in self.turn_rules(node):
            if incoming_way != from_way:
                continue
            if kind.startswith("only_") and (outgoing_way != to_way or kind == "only_u_turn" and from_way == to_way):
                return False
            if kind.startswith("no_") and outgoing_way == to_way:
                # Immediate reversal of a segment is already excluded by the search.
                if kind != "no_u_turn" or from_way != to_way:
                    return False
        return True

    @lru_cache(maxsize=32_768)
    def reaches_network(self, node: int, inbound: bool, excluded_segment: int, way_id: int) -> bool:
        queue = [(0.0, node, excluded_segment, way_id, 0)]
        visited: set[tuple[int, int, int]] = set()
        while queue and len(visited) < MAX_NEIGHBOURS:
            travelled, current, previous, previous_way, first_public_way = heappop(queue)
            key = current, previous, first_public_way
            if key in visited:
                continue
            visited.add(key)
            for seg_id, road_way, road_type, length, access, conditional, neighbour in self.adjacent(current, inbound):
                if seg_id in {excluded_segment, previous} or conditional or access not in UNRESTRICTED_ACCESS:
                    continue
                total = travelled + length
                if total > MAX_NETWORK_SEARCH_M:
                    continue
                incoming, outgoing = (road_way, previous_way) if inbound else (previous_way, road_way)
                if not self.turn_allowed(current, incoming, outgoing):
                    continue
                public_way = first_public_way
                if road_type in PUBLIC_HIGHWAYS:
                    if road_type in THROUGH_HIGHWAYS:
                        return True
                    if first_public_way and road_way != first_public_way and total >= MIN_LOCAL_NETWORK_M:
                        return True
                    public_way = first_public_way or road_way
                if (neighbour, seg_id, public_way) not in visited:
                    heappush(queue, (total, neighbour, seg_id, road_way, public_way))
        return False

    def feasible_directions(self, candidate: Candidate) -> AccessDirections:
        segment = candidate.segment
        edge = segment.id, segment.way_id
        return AccessDirections(
            enter_from_u=bool(segment.forward and self.reaches_network(segment.u, True, *edge)),
            enter_from_v=bool(segment.backward and self.reaches_network(segment.v, True, *edge)),
            exit_to_u=bool(segment.backward and self.reaches_network(segment.u, False, *edge)),
            exit_to_v=bool(segment.forward and self.reaches_network(segment.v, False, *edge)),
            allow_turnaround=segment.highway == "service" and (
                segment.service in {"parking_aisle", "driveway"} or candidate.direct_poi
            ),
        )


def choose_poi(station: Station, graph: RoadGraph) -> PointOfInterest | None:
    station_name = station.search_name
    candidates = []
    for poi in graph.nearby_pois(station):
        distance = point_distance(station.latitude, station.longitude, poi.latitude, poi.longitude)
        name = normalize_name(poi.name)
        names_agree = (bool(name) and name == station_name) or (
            min(len(name), len(station_name)) >= 5 and (name in station_name or station_name in name)
        )
        if (names_agree and distance <= 65) or (not name and distance <= 18):
            candidates.append((not names_agree, distance, poi.osm_type, poi.osm_id, poi))
    if candidates:
        return min(candidates, key=lambda item: item[:-1])[-1]
    return None


def candidate_at(segment: Segment, station: Station, poi: PointOfInterest | None) -> Candidate:
    latitude, longitude = (poi.latitude, poi.longitude) if poi else (station.latitude, station.longitude)
    fraction, snap_latitude, snap_longitude, anchor_distance = project(segment, latitude, longitude)
    direct_poi = bool(poi and poi.osm_type == "node" and poi.osm_id in (segment.u, segment.v))
    distance = point_distance(station.latitude, station.longitude, snap_latitude, snap_longitude)
    return Candidate(segment, fraction, snap_latitude, snap_longitude, distance, anchor_distance, direct_poi)


def segment_problem(segment: Segment) -> str:
    if segment.highway not in ATTACHABLE_HIGHWAYS:
        return "controlled_access_or_unsuitable_road"
    if segment.layer or segment.bridge or segment.tunnel:
        return "grade_separated_road"
    if segment.conditional:
        return "conditional_road_rule"
    if segment.access not in UNRESTRICTED_ACCESS | CONDITIONAL_ACCESS:
        return "road_access_restricted"
    if segment.service in {"emergency_access", "drive-through"}:
        return "unsuitable_service_road"
    return ""


def crosses_main_carriageway(candidate: Candidate, station: Station, carriageways: Iterable[Segment]) -> bool:
    ax, ay = station.longitude, station.latitude
    bx, by = candidate.longitude, candidate.latitude
    for road in carriageways:
        cx, cy, dx, dy = road.u_lon, road.u_lat, road.v_lon, road.v_lat
        a = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        b = (bx - ax) * (dy - ay) - (by - ay) * (dx - ax)
        c = (dx - cx) * (ay - cy) - (dy - cy) * (ax - cx)
        d = (dx - cx) * (by - cy) - (dy - cy) * (bx - cx)
        if a * b < 0 and c * d < 0:
            return True
    return False


def assess(
    graph: RoadGraph, station: Station, candidate: Candidate, poi: PointOfInterest | None,
    carriageways: Iterable[Segment] = (),
) -> Assessment:
    segment = candidate.segment
    problem = segment_problem(segment)
    if problem:
        return Assessment(candidate, "rejected", "", problem)
    if crosses_main_carriageway(candidate, station, carriageways):
        return Assessment(candidate, "rejected", "", "would_cross_main_carriageway")
    if not (segment.forward or segment.backward):
        return Assessment(candidate, "rejected", "", "no_legal_direction")
    directions = graph.feasible_directions(candidate)
    name = station.search_name
    restricted_site = station.usage not in {"", "미확인", "공용"} or any(word in name for word in RESTRICTED_SITE_WORDS)
    public_site = station.usage == "공용" or any(word in name for word in PUBLIC_SITE_WORDS)
    rest_area = any(word in name for word in REST_AREA_WORDS)
    explicit_public = bool(poi and poi.access in EXPLICIT_PUBLIC_ACCESS)
    method = ""

    if not (directions.forward or directions.backward):
        reason = "public_road_ingress_egress_unverified"
    elif poi and poi.access not in UNRESTRICTED_ACCESS:
        reason = "charging_poi_access_restricted"
    elif restricted_site:
        reason = "facility_access_unverified"
    elif segment.access in CONDITIONAL_ACCESS:
        reason = f"road_access_{segment.access}"
    elif candidate.direct_poi:
        method, reason = "osm_charging_node", ""
    elif rest_area and segment.highway != "service":
        reason = "rest_area_entrance_unverified"
    elif poi and candidate.anchor_distance <= 18 and segment.highway == "service":
        method, reason = "osm_charging_poi", ""
    elif segment.highway == "service" and candidate.distance <= 22 and (public_site or rest_area or explicit_public):
        method, reason = "inferred_driveway", ""
    else:
        reason = "vehicle_entrance_unverified"

    return Assessment(candidate, "matched" if method else "review", method, reason, directions)


def close_competing_road(best: Assessment, other: Assessment, station: Station) -> bool:
    a, b = best.candidate, other.candidate
    if b.segment.way_id == a.segment.way_id or {a.segment.u, a.segment.v} & {b.segment.u, b.segment.v}:
        return False
    if a.direct_poi or (a.segment.highway == "service") != (b.segment.highway == "service"):
        return False
    if other.status == "rejected" or not (other.directions.forward or other.directions.backward):
        return False
    if abs(a.anchor_distance - b.anchor_distance) > 5:
        return False
    gap = point_distance(a.latitude, a.longitude, b.latitude, b.longitude)
    return gap >= 4 or any(word in station.search_name for word in REST_AREA_WORDS)


def match_station(
    graph: RoadGraph, station: Station, radius: float,
) -> tuple[PointOfInterest | None, Assessment | None, list[Assessment]]:
    poi = choose_poi(station, graph)
    segments = list(graph.candidate_segments(station, radius))
    carriageways = [
        segment for segment in segments
        if segment.highway in MAIN_CARRIAGEWAYS and not (segment.layer or segment.bridge or segment.tunnel)
    ]
    candidates = []
    for segment in segments:
        candidate = candidate_at(segment, station, poi)
        if candidate.distance <= radius:
            candidates.append(candidate)
    candidates.sort(key=lambda c: (not c.direct_poi, c.anchor_distance, c.segment.id))
    assessed: list[Assessment] = []
    eligible = 0
    rejected = 0
    for candidate in candidates:
        if segment_problem(candidate.segment):
            if rejected < 2:
                assessed.append(assess(graph, station, candidate, poi))
                rejected += 1
        elif eligible < CHECK_CANDIDATES:
            assessed.append(assess(graph, station, candidate, poi, carriageways))
            eligible += 1
        if eligible >= CHECK_CANDIDATES and rejected >= 2:
            break

    priority = {"osm_charging_node": 0, "osm_charging_poi": 1, "inferred_driveway": 2}
    assessed.sort(key=lambda item: (
        item.status == "rejected", not (item.directions.forward or item.directions.backward), priority.get(item.method, 4),
        item.candidate.anchor_distance, item.candidate.segment.id,
    ))
    if not assessed:
        return poi, None, []
    best = assessed[0]
    if best.status == "matched" and any(close_competing_road(best, other, station) for other in assessed[1:]):
        best = Assessment(best.candidate, "review", "", "multiple_plausible_vehicle_entrances", best.directions)
        assessed[0] = best
    return poi, best, assessed[:REPORTED_CANDIDATES]


def as_row(station: Station, poi: PointOfInterest | None, assessment: Assessment | None) -> dict:
    row = {
        "station_id": station.id, "station_name": station.name, "station_address": station.address,
        "usage": station.usage,
        "latitude": station.latitude, "longitude": station.longitude, "charger_count": station.charger_count,
        "poi_type": poi.osm_type if poi else "", "poi_id": poi.osm_id if poi else "",
    }
    if assessment is None:
        row.update(status="unmatched", reason="no_road_candidate_in_radius")
        return row
    candidate = assessment.candidate
    segment = candidate.segment
    directions = assessment.directions
    row.update(
        status="unmatched" if assessment.status == "rejected" else assessment.status,
        method=assessment.method, reason=assessment.reason, segment_id=segment.id, way_id=segment.way_id,
        u=segment.u, v=segment.v, fraction=round(candidate.fraction, 8), snap_latitude=round(candidate.latitude, 8),
        snap_longitude=round(candidate.longitude, 8), distance_m=round(candidate.distance, 2),
        forward=int(directions.forward), backward=int(directions.backward), highway=segment.highway,
        enter_from_u=int(directions.enter_from_u), enter_from_v=int(directions.enter_from_v),
        exit_to_u=int(directions.exit_to_u), exit_to_v=int(directions.exit_to_v),
        allow_turnaround=int(directions.allow_turnaround),
        service=segment.service, access=segment.access,
    )
    return row


def match_all(
    graph_path: Path, charger_path: Path, output: Path, candidates_path: Path, radius: float,
    usage_path: Path | None = None,
) -> dict[str, int]:
    if output.resolve() == candidates_path.resolve():
        raise ValueError("Output paths must be different")
    inputs = {graph_path.resolve(), charger_path.resolve()}
    if usage_path is not None:
        inputs.add(usage_path.resolve())
    if output.resolve() in inputs or candidates_path.resolve() in inputs:
        raise ValueError("Output paths must differ from input paths")
    output.parent.mkdir(parents=True, exist_ok=True)
    candidates_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(f"{graph_path.resolve().as_uri()}?mode=ro", uri=True)
    counts = {"matched": 0, "review": 0, "unmatched": 0}
    temp_output = temp_candidates = None
    try:
        graph = RoadGraph(connection)
        with tempfile.NamedTemporaryFile("w", dir=output.parent, encoding="utf-8-sig", newline="", delete=False) as matches:
            temp_output = Path(matches.name)
            with tempfile.NamedTemporaryFile("w", dir=candidates_path.parent, encoding="utf-8-sig", newline="", delete=False) as options:
                temp_candidates = Path(options.name)
                writer = csv.DictWriter(matches, fieldnames=CONNECTION_FIELDS)
                diagnostics = csv.DictWriter(options, fieldnames=CANDIDATE_FIELDS)
                writer.writeheader()
                diagnostics.writeheader()
                for index, station in enumerate(read_stations(charger_path, usage_path), 1):
                    poi, best, alternatives = match_station(graph, station, radius)
                    row = as_row(station, poi, best)
                    writer.writerow(row)
                    counts[row["status"]] += 1
                    for rank, alternative in enumerate(alternatives, 1):
                        segment = alternative.candidate.segment
                        diagnostics.writerow(as_row(station, poi, alternative) | {
                            "status": alternative.status, "candidate_rank": rank,
                            "segment_forward": int(segment.forward), "segment_backward": int(segment.backward),
                        })
                    if index % 250 == 0:
                        print(f"Processed {index:,} stations: {counts}", flush=True)
        temp_candidates.replace(candidates_path)
        temp_output.replace(output)
    finally:
        connection.close()
        for temporary in (temp_output, temp_candidates):
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=DATA_DIR / "road-graph.sqlite")
    parser.add_argument("--chargers", type=Path, default=DATA_DIR / "kepco-chargers-with-coordinates.csv")
    parser.add_argument("--station-usage", type=Path, help="Defaults to kepco-station-usage.csv alongside the charger CSV if present")
    parser.add_argument("--output", type=Path, default=DATA_DIR / "station-connections.csv")
    parser.add_argument("--candidates-output", type=Path, default=DATA_DIR / "station-connection-candidates.csv")
    parser.add_argument("--radius-m", type=float, default=120)
    args = parser.parse_args()
    if args.radius_m <= 0 or not math.isfinite(args.radius_m):
        parser.error("--radius-m must be a finite positive distance")
    usage_path = args.station_usage
    if usage_path is None:
        local_usage = args.chargers.with_name("kepco-station-usage.csv")
        if local_usage.is_file():
            usage_path = local_usage
    counts = match_all(args.graph, args.chargers, args.output, args.candidates_output, args.radius_m, usage_path)
    print(f"Station connections: {counts}")
    print(f"Connections: {args.output}")
    print(f"Candidate details: {args.candidates_output}")


if __name__ == "__main__":
    main()

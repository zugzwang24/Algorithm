"""Build a disk-backed passenger-car graph from an OpenStreetMap snapshot."""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

import osmium


PROJECT_DATA = Path(__file__).resolve().parents[2] / "data" / "ev"
ROAD_SPEED_KPH = {
    "motorway": 100,
    "motorway_link": 50,
    "trunk": 80,
    "trunk_link": 45,
    "primary": 60,
    "primary_link": 40,
    "secondary": 50,
    "secondary_link": 35,
    "tertiary": 45,
    "tertiary_link": 30,
    "unclassified": 35,
    "residential": 30,
    "living_street": 15,
    "service": 15,
    "road": 25,
    "track": 15,
    "pedestrian": 10,
}
ACCESS_KEYS = ("motorcar", "motor_vehicle", "vehicle", "access")
ALLOWED_ACCESS = {"yes", "designated", "permissive", "official", "destination", "customers"}
OPEN_BARRIERS = {"entrance", "cattle_grid", "toll_booth", "border_control", "sally_port"}
HARD_BARRIERS = {"bollard", "block", "bus_trap", "cycle_barrier", "wall", "fence", "kerb"}
CONDITIONAL_TAGS = tuple(
    f"{key}{suffix}:conditional"
    for key in (*ACCESS_KEYS, "oneway", "oneway:motorcar", "oneway:motor_vehicle", "oneway:vehicle")
    for suffix in ("", ":forward", ":backward")
)
SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE nodes(id INTEGER PRIMARY KEY, lon REAL NOT NULL, lat REAL NOT NULL);
CREATE TABLE segments(
    id INTEGER PRIMARY KEY,
    way_id INTEGER NOT NULL,
    u INTEGER NOT NULL REFERENCES nodes(id),
    v INTEGER NOT NULL REFERENCES nodes(id),
    length_m REAL NOT NULL CHECK(length_m > 0),
    speed_kph REAL NOT NULL CHECK(speed_kph > 0),
    highway TEXT NOT NULL,
    service TEXT NOT NULL,
    access TEXT NOT NULL,
    name TEXT NOT NULL,
    forward INTEGER NOT NULL CHECK(forward IN (0, 1)),
    backward INTEGER NOT NULL CHECK(backward IN (0, 1)),
    layer INTEGER NOT NULL,
    bridge INTEGER NOT NULL CHECK(bridge IN (0, 1)),
    tunnel INTEGER NOT NULL CHECK(tunnel IN (0, 1)),
    conditional INTEGER NOT NULL CHECK(conditional IN (0, 1)),
    access_forward TEXT NOT NULL,
    access_backward TEXT NOT NULL,
    speed_forward_kph REAL NOT NULL CHECK(speed_forward_kph > 0),
    speed_backward_kph REAL NOT NULL CHECK(speed_backward_kph > 0),
    CHECK(forward + backward >= 1)
);
CREATE VIRTUAL TABLE segment_index USING rtree(id,min_lon,max_lon,min_lat,max_lat);
CREATE TABLE way_conditions(
    way_id INTEGER NOT NULL, tag TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY(way_id, tag)
) WITHOUT ROWID;
CREATE TABLE barriers(
    node_id INTEGER PRIMARY KEY, lon REAL NOT NULL, lat REAL NOT NULL,
    barrier TEXT NOT NULL, access TEXT NOT NULL, blocks_car INTEGER NOT NULL
);
CREATE TABLE charging_pois(
    id INTEGER PRIMARY KEY, osm_type TEXT NOT NULL, osm_id INTEGER NOT NULL,
    lon REAL NOT NULL, lat REAL NOT NULL, name TEXT NOT NULL, access TEXT NOT NULL,
    UNIQUE(osm_type, osm_id)
);
CREATE VIRTUAL TABLE charging_poi_index USING rtree(id,min_lon,max_lon,min_lat,max_lat);
CREATE TABLE turn_restrictions(
    relation_id INTEGER PRIMARY KEY, restriction TEXT NOT NULL,
    conditional TEXT NOT NULL, except_modes TEXT NOT NULL
);
CREATE TABLE restriction_members(
    relation_id INTEGER NOT NULL REFERENCES turn_restrictions(relation_id),
    position INTEGER NOT NULL, role TEXT NOT NULL, osm_type TEXT NOT NULL, osm_id INTEGER NOT NULL,
    PRIMARY KEY(relation_id, position)
) WITHOUT ROWID;
"""
INDEXES = """
CREATE INDEX segments_u ON segments(u);
CREATE INDEX segments_v ON segments(v);
CREATE INDEX segments_way_id ON segments(way_id);
CREATE INDEX restriction_members_osm_id ON restriction_members(osm_type,osm_id);
CREATE VIEW directed_edges AS
    SELECT id AS segment_id, way_id, u AS from_node, v AS to_node, 1 AS direction,
        length_m, speed_forward_kph AS speed_kph, length_m * 3.6 / speed_forward_kph AS travel_s,
        access_forward AS access, conditional
    FROM segments WHERE forward=1
    UNION ALL
    SELECT id, way_id, v, u, -1, length_m, speed_backward_kph, length_m * 3.6 / speed_backward_kph,
        access_backward, conditional
    FROM segments WHERE backward=1;
"""
SPEED_NUMBER = re.compile(r"(\d+(?:\.\d+)?)\s*(mph|km/h|kmh|kph)?", re.IGNORECASE)


def access_value(tags, direction=""):
    for key in ACCESS_KEYS:
        value = (tags.get(f"{key}:{direction}") if direction else None) or tags.get(key)
        if value:
            return value.lower().strip()
    return ""


def speed_kph(value, default):
    if value:
        match = SPEED_NUMBER.fullmatch(value.strip())
        if match:
            speed = float(match[1])
            if match[2] and match[2].lower() == "mph":
                speed *= 1.609344
            if math.isfinite(speed) and speed > 0:
                return speed
    return default


def directions(tags, highway):
    oneway = next((tags.get(key) for key in (
        "oneway:motorcar", "oneway:motor_vehicle", "oneway:vehicle", "oneway",
    ) if tags.get(key)), "")
    if oneway in {"yes", "1", "true"}:
        return True, False
    if oneway == "-1":
        return False, True
    if oneway in {"no", "0", "false"}:
        return True, True
    if oneway:
        return False, False
    implied = highway in {"motorway", "motorway_link"} or tags.get("junction") == "roundabout"
    return True, not implied


def layer_number(tags):
    try:
        return int(tags.get("layer", "0"))
    except ValueError:
        return 0


def distance_m(lon1, lat1, lon2, lat2):
    mean_lat = math.radians((lat1 + lat2) / 2)
    return 111_195.08 * math.hypot((lon2 - lon1) * math.cos(mean_lat), lat2 - lat1)


def road_attributes(tags):
    highway = tags.get("highway", "")
    service = tags.get("service", "")
    if highway not in ROAD_SPEED_KPH or tags.get("area") == "yes" or tags.get("route") == "ferry":
        return None
    if service == "emergency_access":
        return None
    if highway in {"track", "pedestrian"} and not any(tags.get(key) for key in ACCESS_KEYS[:-1]):
        return None

    forward, backward = directions(tags, highway)
    access_forward = access_value(tags, "forward")
    access_backward = access_value(tags, "backward")
    forward &= not access_forward or access_forward in ALLOWED_ACCESS
    backward &= not access_backward or access_backward in ALLOWED_ACCESS
    if not (forward or backward):
        return None

    speed = speed_kph(tags.get("maxspeed"), ROAD_SPEED_KPH[highway])
    speed_forward = speed_kph(tags.get("maxspeed:forward"), speed)
    speed_backward = speed_kph(tags.get("maxspeed:backward"), speed)
    conditions = [(key, value) for key in CONDITIONAL_TAGS if (value := tags.get(key))]
    if value := tags.get("maxspeed:conditional"):
        conditions.append(("maxspeed:conditional", value))
    access = access_forward if forward else access_backward
    if forward and backward:
        access = next((value for value in (access_forward, access_backward)
                       if value in {"destination", "customers"}), access_forward or access_backward)
    return (
        speed, highway, service, access, tags.get("name", ""), forward, backward,
        layer_number(tags), tags.get("bridge", "no") != "no", tags.get("tunnel", "no") != "no",
        any(tag != "maxspeed:conditional" for tag, _ in conditions),
        access_forward, access_backward, speed_forward, speed_backward,
    ), conditions


class GraphWriter(osmium.SimpleHandler):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.nodes = {}
        self.segments = []
        self.blocked = set()
        self.segment_count = 0
        self.arc_count = 0

    def node(self, node):
        if not node.location.valid():
            return
        tags = node.tags
        if tags.get("amenity") == "charging_station":
            self.charger("node", node.id, node.location.lon, node.location.lat, tags)
        if barrier := tags.get("barrier"):
            access = access_value(tags)
            conditional = any(tags.get(tag) for tag in CONDITIONAL_TAGS)
            permits_car = access in ALLOWED_ACCESS or (not access and barrier in OPEN_BARRIERS)
            physically_blocking = barrier in HARD_BARRIERS and tags.get("bollard") not in {"removable", "rising"}
            blocked = not permits_car or physically_blocking or tags.get("locked") == "yes" or conditional
            if blocked:
                self.blocked.add(node.id)
            self.db.execute(
                "INSERT INTO barriers VALUES (?,?,?,?,?,?)",
                (node.id, node.location.lon, node.location.lat, barrier, access, blocked),
            )

    def charger(self, osm_type, osm_id, lon, lat, tags):
        self.db.execute(
            "INSERT INTO charging_pois(osm_type,osm_id,lon,lat,name,access) VALUES (?,?,?,?,?,?)",
            (osm_type, osm_id, lon, lat, tags.get("name", ""), access_value(tags)),
        )

    def way(self, way):
        tags = way.tags
        attributes = road_attributes(tags)
        if tags.get("amenity") == "charging_station":
            nodes = list((n.ref, n.location.lon, n.location.lat) for n in way.nodes if n.location.valid())
            if len(nodes) > 1 and nodes[0][0] == nodes[-1][0]:
                nodes.pop()
            if nodes:
                self.charger("way", way.id, sum(n[1] for n in nodes) / len(nodes),
                             sum(n[2] for n in nodes) / len(nodes), tags)
        if attributes is None:
            return

        segment_values, conditions = attributes
        if conditions:
            self.db.executemany("INSERT INTO way_conditions VALUES (?,?,?)",
                                ((way.id, key, value) for key, value in conditions))
        previous = None
        for ref in way.nodes:
            if not ref.location.valid() or ref.ref in self.blocked:
                previous = None
                continue
            current = ref.ref, ref.location.lon, ref.location.lat
            if previous is not None and current != previous:
                self.add_segment(way.id, previous, current, segment_values)
            previous = current
        if len(self.segments) >= 50_000:
            self.flush()

    def add_segment(self, way_id, start, end, values):
        u, lon1, lat1 = start
        v, lon2, lat2 = end
        length = distance_m(lon1, lat1, lon2, lat2)
        if not length:
            # Distinct OSM nodes with identical coordinates can share a way. Keep their topology.
            length = 0.01
        self.nodes[u] = start
        self.nodes[v] = end
        self.segments.append((way_id, u, v, length, *values))
        self.arc_count += values[5] + values[6]

    def relation(self, relation):
        tags = relation.tags
        relation_type = tags.get("type", "")
        if relation_type not in {"restriction", "restriction:motorcar", "restriction:motor_vehicle", "restriction:vehicle"}:
            return
        restriction = next((tags.get(key) for key in (
            "restriction:motorcar", "restriction:motor_vehicle", "restriction:vehicle", "restriction",
        ) if tags.get(key)), "")
        conditional = next((tags.get(key) for key in (
            "restriction:motorcar:conditional", "restriction:motor_vehicle:conditional",
            "restriction:vehicle:conditional", "restriction:conditional",
        ) if tags.get(key)), "")
        if restriction or conditional:
            self.db.execute("INSERT INTO turn_restrictions VALUES (?,?,?,?)",
                            (relation.id, restriction, conditional, tags.get("except", "")))
            self.db.executemany("INSERT INTO restriction_members VALUES (?,?,?,?,?)", (
                (relation.id, i, member.role, member.type, member.ref)
                for i, member in enumerate(relation.members)
            ))

    def flush(self):
        if not self.segments:
            return
        self.db.executemany("INSERT OR IGNORE INTO nodes VALUES (?,?,?)", self.nodes.values())
        self.db.executemany("""
            INSERT INTO segments(way_id,u,v,length_m,speed_kph,highway,service,access,name,
                                 forward,backward,layer,bridge,tunnel,conditional,access_forward,
                                 access_backward,speed_forward_kph,speed_backward_kph)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, self.segments)
        self.segment_count += len(self.segments)
        self.nodes.clear()
        self.segments.clear()
        if self.segment_count % 250_000 < 50_000:
            print(f"Stored {self.segment_count:,} road segments", flush=True)


def build_graph(osm_path, output, location_index):
    if output.exists():
        raise FileExistsError(f"Output exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, prefix=f".{output.stem}-", suffix=".sqlite", delete=False) as file:
        temporary = Path(file.name)
    try:
        with closing(sqlite3.connect(temporary)) as db:
            # The temporary file is invisible to consumers until the build has committed.
            db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-128000;" + SCHEMA)
            print(f"Reading {osm_path}", flush=True)
            with osmium.io.Reader(str(osm_path)) as reader:
                header = reader.header()
                snapshot = header.get("osmosis_replication_timestamp") or header.get("timestamp")
            graph = GraphWriter(db)
            graph.apply_file(
                str(osm_path), locations=True, idx=location_index,
                filters=[osmium.filter.KeyFilter("highway", "amenity", "barrier", "type")],
            )
            graph.flush()
            if not graph.segment_count:
                raise ValueError("No drivable road segments were found in the input")
            db.commit()
            print(f"Indexing {graph.segment_count:,} road segments", flush=True)
            db.executescript(INDEXES)
            db.execute("""
                INSERT INTO segment_index
                SELECT s.id,min(a.lon,b.lon),max(a.lon,b.lon),min(a.lat,b.lat),max(a.lat,b.lat)
                FROM segments s JOIN nodes a ON a.id=s.u JOIN nodes b ON b.id=s.v
            """)
            db.execute("INSERT INTO charging_poi_index SELECT id,lon,lon,lat,lat FROM charging_pois")
            sizes = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                     for table in ("nodes", "segments", "turn_restrictions", "charging_pois", "barriers")}
            sizes["directed_edges"] = graph.arc_count
            db.executemany("INSERT INTO metadata VALUES (?,?)", {
                "schema_version": "1",
                "source_file": osm_path.name,
                "source_size_bytes": str(osm_path.stat().st_size),
                "source_snapshot_utc": snapshot or "",
                "mode": "motorcar",
                "counts": json.dumps(sizes, sort_keys=True),
            }.items())
            db.commit()
            db.execute("PRAGMA optimize")

        temporary.rename(output)
        print(f"Saved {output}: {json.dumps(sizes, sort_keys=True)}", flush=True)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--osm", type=Path, default=PROJECT_DATA / "raw/osm/south-korea-261128.osm.pbf")
    parser.add_argument("--output", type=Path, default=PROJECT_DATA / "processed/road-graph.sqlite")
    parser.add_argument("--location-index", default="flex_mem", help="Osmium node location cache type")
    args = parser.parse_args()
    build_graph(args.osm, args.output, args.location_index)


if __name__ == "__main__":
    main()

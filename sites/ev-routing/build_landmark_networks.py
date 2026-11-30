"""Prepare directed, time/energy landmark road legs from the project's South Korea OSM snapshot.

Each extracted corridor includes every motorcar-accessible segment in its rectangle.
Four positive time/distance weightings expose both extremes and two interior tradeoffs;
a battery-constrained road search in the UI also retains nondominated intermediate labels.
The benchmark never interprets these sampled legs as a complete national Pareto set.
"""

import argparse
import csv
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from route_engine import EVRouter, RoadGraph

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent.parent / "data/ev/processed"
OUTPUT = ROOT / "experiments/multistop-landmark-networks.json"

# Endpoint keys resolve to rail POIs in the local OSM place index. Stations are KEPCO IDs.
# Distinct western/eastern rectangles, without a shared charging site, test portability.
CORRIDORS = {
    "southwest": {
        "bounds": (126.28, 34.70, 127.56, 36.43),
        "places": {
            "daejeon": ("대전역", "대전역", "Daejeon Station"),
            "jeonju": ("전주역", "전주", "Jeonju|전주역"),
            "gwangju": ("광주송정역", "광주송정", "Gwangju Songjeong|광주송정역"),
            "mokpo": ("목포역", "목포", "Mokpo|목포역"),
        },
        "stations": ["446", "4537", "5012", "3098", "4670", "5192", "3421", "5905", "244", "294", "2489"],
        "pairs": [("daejeon", "mokpo"), ("daejeon", "gwangju"), ("jeonju", "mokpo")],
    },
    "east-coast": {
        "bounds": (128.73, 34.99, 129.67, 37.86),
        "places": {
            "busan": ("부산역", "부산역", "Busan Station"),
            "pohang": ("포항역", "포항", "Pohang|포항역"),
            "gangneung": ("강릉역", "강릉", "Gangneung|강릉역"),
            "donghae": ("동해역", "동해", "Donghae"),
        },
        "stations": ["4817", "2203", "367", "2516", "4434", "5643", "4858", "5243", "4611", "2100"],
        "pairs": [("busan", "gangneung"), ("busan", "donghae"), ("pohang", "gangneung")],
    },
}
WEIGHTS = (
    ("minimum time", 1.0, 0.0),
    ("light distance penalty", 1.0, 0.03),
    ("larger distance penalty", 1.0, 0.12),
    ("minimum distance", 0.0, 1.0),
)


def access_graph(connection, graph, bounds):
    west, south, east, north = bounds
    rows = connection.execute(
        """
        SELECT s.id,s.way_id,s.u,s.v,s.length_m,
               CASE WHEN s.forward=1 AND s.access_forward IN ('','yes','designated','permissive','official','public')
                    THEN 3.6*s.length_m/min(120,s.speed_forward_kph) ELSE 0 END,
               CASE WHEN s.backward=1 AND s.access_backward IN ('','yes','designated','permissive','official','public')
                    THEN 3.6*s.length_m/min(120,s.speed_backward_kph) ELSE 0 END
        FROM segment_index i CROSS JOIN segments s
        WHERE i.min_lon>=? AND i.max_lon<=? AND i.min_lat>=? AND i.max_lat<=?
          AND i.id=s.id AND s.conditional=0
          AND ((s.forward=1 AND s.access_forward IN ('','yes','designated','permissive','official','public'))
          OR (s.backward=1 AND s.access_backward IN ('','yes','designated','permissive','official','public')))
    """,
        (west, east, south, north),
    )
    raw = np.fromiter(
        rows,
        dtype=[
            ("seg", "i8"),
            ("way", "i8"),
            ("u", "i8"),
            ("v", "i8"),
            ("metres", "f8"),
            ("forward", "f8"),
            ("back", "f8"),
        ],
    )
    f, b = raw["forward"] > 0, raw["back"] > 0

    def both(a, b_field=None):
        return np.concatenate((raw[a][f], raw[b_field or a][b]))

    segment, way, u, v, length, seconds = (
        both("seg"),
        both("way"),
        both("u", "v"),
        both("v", "u"),
        both("metres"),
        both("forward", "back"),
    )
    ii = np.arange(len(segment), dtype=np.int32)
    # Outgoing arcs are indexed by their origin. Each incoming arc can transition to
    # every legal outgoing arc at its arrival intersection.
    order = np.argsort(u, kind="stable").astype(np.int32)
    sorted_u = u[order]
    lower = np.searchsorted(sorted_u, v)
    upper = np.searchsorted(sorted_u, v, side="right")
    counts = upper - lower
    left = np.repeat(ii, counts)
    base = np.repeat(lower - (np.cumsum(counts) - counts), counts)
    right = order[base + np.arange(len(base))]
    permitted = segment[left] != segment[right]
    special = np.flatnonzero(np.isin(v[left], list(graph.turns)))
    for pos in special:
        i, j = left[pos], right[pos]
        permitted[pos] = graph.turn_allowed(
            int(v[i]), int(segment[i]), int(way[i]), int(segment[j]), int(way[j])
        )
    left, right = left[permitted], right[permitted]
    return (segment, way, u, v, length, seconds, left, right)


def road_legs(connection, graph, anchors, bounds, *, trace_pairs=(), trace_sink=None):
    segment, way, u, v, length, seconds, left, right = access_graph(connection, graph, bounds)
    n = len(u)
    names = list(anchors)
    count = len(names)
    extra_from = []
    extra_to = []
    extra_length = []
    extra_seconds = []

    def link(a, b, metres, time):
        extra_from.append(a)
        extra_to.append(b)
        extra_length.append(metres)
        extra_seconds.append(time)

    for k, name in enumerate(names):
        anchor = anchors[name]
        source = n + k
        sink = n + count + k
        for a in anchor.departure_arcs():
            if a.segment:
                matches = np.flatnonzero((segment == a.segment) & (v == a.node))
                if len(matches) != 1:
                    raise ValueError(f"Departure {name} absent from corridor")
                link(source, int(matches[0]), a.metres, a.seconds)
            else:
                for j in np.flatnonzero(u == a.node):
                    link(source, int(j), length[j], seconds[j])
        for tail in anchor.arrival_arcs():
            for i in np.flatnonzero(v == tail.node):
                if graph.turn_allowed(tail.node, int(segment[i]), int(way[i]), tail.segment, tail.way):
                    link(int(i), sink, tail.metres, tail.seconds)
        for o, other in enumerate(names):
            if name != other:
                same = graph.same_segment(anchor, anchors[other], None, None, math.inf)
                if same:
                    link(source, n + count + o, same.metres, same.seconds)

    # Collapse duplicate virtual arcs from a point that lies exactly on a road node.
    # For any one endpoint such duplicates describe the same directed segment.
    virtual = {}
    for i, j, m, t in zip(extra_from, extra_to, extra_length, extra_seconds):
        old = virtual.get((i, j))
        if old is None or (m, t) < old:
            virtual[i, j] = (m, t)
    extra_from, extra_to = zip(*virtual)
    extra_length, extra_seconds = zip(*virtual.values())
    rows = np.concatenate((left, np.asarray(extra_from, dtype=np.int32)))
    cols = np.concatenate((right, np.asarray(extra_to, dtype=np.int32)))
    m = np.concatenate((length[right], extra_length))
    t = np.concatenate((seconds[right], extra_seconds))
    sort = np.lexsort((cols, rows))
    rows, cols, m, t = rows[sort], cols[sort], m[sort], t[sort]
    size = n + 2 * count
    ptr = np.zeros(size + 1, dtype=np.int32)
    ptr[1:] = np.cumsum(np.bincount(rows, minlength=size), dtype=np.int32)
    source_ids = np.arange(n, n + count, dtype=np.int32)
    all_legs = {}
    # All equal-objective physical paths have positive road weights. Virtual terminal
    # edges can be zero; the directed super-source/sink topology prevents zero cycles.
    for policy, wt, wm in WEIGHTS:
        print("  scoring", policy, flush=True)
        matrix = csr_matrix((wt * t + wm * m, cols, ptr), shape=(size, size))
        for k, source in enumerate(source_ids):
            _, prev = dijkstra(matrix, directed=True, indices=source, return_predecessors=True)
            for j, dest in enumerate(names):
                target = n + count + j
                if j == k or prev[target] < 0:
                    continue
                pair = (names[k], dest)
                trace = [] if pair in trace_pairs else None
                dist = time = 0.0
                cur = target
                while cur != source:
                    if trace is not None and cur < n:
                        trace.append(int(v[cur]))
                    prior = prev[cur]
                    begin, end = ptr[prior], ptr[prior + 1]
                    pos = begin + np.searchsorted(cols[begin:end], cur)
                    dist += m[pos]
                    time += t[pos]
                    cur = prior
                key = (round(dist / 1000, 6), round(time, 4))
                all_legs.setdefault(pair, {}).setdefault(key, []).append(policy)
                if trace is not None:
                    trace_sink(pair, policy, key, reversed(trace))
    legs = []
    for (source, dest), options in sorted(all_legs.items()):
        fastest = math.inf
        for (km, sec), policies in sorted(options.items()):
            if sec >= fastest:
                continue
            fastest = sec
            legs.append(
                {"from": source, "to": dest, "distanceKm": km, "driveSeconds": sec, "roadObjectives": policies}
            )
    return legs, {
        "directedRoadArcs": n,
        "permittedRoadTransitions": len(left),
        "reachableOrderedPairs": len(all_legs),
        "multipleAlternativePairs": sum(
            sum(leg["from"] == a and leg["to"] == b for leg in legs) > 1 for a, b in all_legs
        ),
    }


def create_corridor(key, spec, router, places, connection):
    graph = RoadGraph(connection)
    anchors = {}
    coordinates = {}
    names = {}
    for tag, (name, label, aliases) in spec["places"].items():
        p = next(
            row
            for row in places
            if row["label"] == label and row["aliases"] == aliases and row["detail"] == "철도역"
        )
        coordinate = (float(p["lat"]), float(p["lon"]))
        anchor = graph.snap(coordinate)
        anchors[tag] = anchor
        coordinates[tag] = coordinate
        names[tag] = name
    available = {station["id"]: station for station in router.stations}
    stations = {}
    for tag in spec["stations"]:
        st = available[tag]
        anc = graph.station_anchor(router._anchors[tag])
        if not anc.turnaround or not tuple(anc.arrival_arcs()) or not tuple(anc.departure_arcs()):
            raise ValueError(f"{tag}: station requires a directional arrival-state split")
        anchors[tag] = anc
        coordinates[tag] = [st["lat"], st["lon"]]
        stations[tag] = {"name": st["name"], "stationId": tag, "powerKw": st["powerKw"]}
    trips = []
    for origin, destination in spec["pairs"]:
        for a, b in [(origin, destination), (destination, origin)]:
            trips.append(
                {
                    "id": f"{key}-{a}-{b}",
                    "origin": a,
                    "destination": b,
                    "originName": names[a],
                    "destinationName": names[b],
                    "category": key,
                    "socLevels": [13, 25, 45],
                }
            )
    print(key, "processing", len(anchors), "anchors", flush=True)
    legs, metrics = road_legs(connection, graph, anchors, spec["bounds"])
    return {
        "id": key,
        "stations": stations,
        "legs": legs,
        "trips": trips,
        "source": {
            "osmExtract": "south-korea-261128.osm.pbf",
            "roadBoundsWsen": spec["bounds"],
            "coordinates": coordinates,
            "roadWeights": WEIGHTS,
            "stationSelection": "Preselected KEPCO sites with routable entry, exit and parking turnaround; mixed rated power.",
            "roadLegMethod": "Directed OSM line graph, with one-node turn restrictions. Retains nondominated paths found by four time/distance weightings within corridor bounds. Zero-weight endpoint arcs represent partial road segments.",
            "missingOrderedPairs": [
                [a, b]
                for a in anchors
                for b in anchors
                if a != b and not any(l["from"] == a and l["to"] == b for l in legs)
            ],
            **metrics,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--corridors", nargs="+", choices=CORRIDORS, default=list(CORRIDORS))
    args = parser.parse_args()
    with (args.data / "osm-places.csv").open(encoding="utf-8-sig", newline="") as f:
        places = list(csv.DictReader(f))
    router = EVRouter(args.data)
    networks = []
    with closing(sqlite3.connect(router.graph_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for key in args.corridors:
            networks.append(create_corridor(key, CORRIDORS[key], router, places, db))
            print("Completed", key, networks[-1]["source"]["reachableOrderedPairs"], flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.output.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"networks": networks}, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(args.output)


if __name__ == "__main__":
    main()

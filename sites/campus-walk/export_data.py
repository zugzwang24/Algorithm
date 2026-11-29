"""Export the saved walking graph and campus features for the static site."""

from __future__ import annotations

import argparse
from ast import literal_eval
from decimal import Decimal
import hashlib
import json
from math import cos, radians
from pathlib import Path
import sys

import networkx as nx
from shapely import from_wkt
from shapely.geometry import Polygon


SITE_DIR = Path(__file__).resolve().parent
REPO_DIR = SITE_DIR.parents[1]
sys.path.insert(0, str(REPO_DIR))

from campus_graph import DEFAULT_BOUNDARY, clip_walk_graph, load_walk_graph
from pareto_routing import _MICROMETERS_PER_METER, _is_stairs


DEFAULT_FEATURES = SITE_DIR / "campus-places.json"
DEFAULT_REGIONAL_FEATURES = SITE_DIR / "regional-places.json"
DEFAULT_SITE_GRAPH = REPO_DIR / "data" / "ku_sejong_walk_5km.graphml"
DEFAULT_OUTPUT = SITE_DIR / "dist" / "network-data.js"
CAMPUS_CENTER = (127.2887154, 36.6105229)
SAMPLE_SOURCE = 11834945261
SAMPLE_TARGET = 9101351910
LANDMARKS = (
    (434752711, "library"),
    (434856622, "student"),
    (235622752, "office"),
    (434856620, "building"),
    (434857746, "building"),
    (434755631, "building"),
    (856399063, "sports"),
    (434856623, "building"),
    (434756113, "building"),
    (434752710, "building"),
    (434858530, "landmark"),
    (434755870, "building"),
    (9101378571, "transport"),
)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def xy(data: dict) -> tuple[float, float]:
    return float(data["x"]), float(data["y"])


def highway_types(data: dict) -> tuple[str, ...]:
    value = data.get("highway")
    if isinstance(value, str) and value.startswith("["):
        value = literal_eval(value)
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return (value,) if value else ()


def edge_path(data: dict, u_xy: tuple[float, float]) -> list[tuple[float, float]] | None:
    raw = data.get("geometry")
    if not raw:
        return None
    coords = [(coord[0], coord[1]) for coord in from_wkt(raw).coords]
    if coords[0] != u_xy and coords[-1] == u_xy:
        coords.reverse()
    return coords


def campus_places(
    features: dict,
    coords: dict[int, tuple[float, float]],
    index: dict[int, int],
    campus_component: set[int],
) -> list[dict]:
    buildings = {item["id"]: item for item in features.get("buildings", [])}
    poi = {item["id"]: item for item in features.get("poi", [])}
    candidates = sorted(campus_component)
    longitude_scale = cos(radians(CAMPUS_CENTER[1]))
    places = []
    for osm_id, category in LANDMARKS:
        if osm_id in buildings:
            item = buildings[osm_id]
            anchor = Polygon(item["ring"]).representative_point()
            lon, lat = anchor.x, anchor.y
        elif osm_id in poi:
            item = poi[osm_id]
            lon, lat = item["lon"], item["lat"]
        else:
            continue
        node = min(candidates, key=lambda n: (
            ((coords[n][0] - lon) * longitude_scale) ** 2 + (coords[n][1] - lat) ** 2
        ))
        places.append({
            "name": item["name"], "lon": lon, "lat": lat,
            "node": index[node], "category": category,
        })
    for osm_id, name in ((SAMPLE_SOURCE, "예시 출발점"), (SAMPLE_TARGET, "예시 도착점")):
        lon, lat = coords[osm_id]
        places.append({
            "name": name, "lon": lon, "lat": lat,
            "node": index[osm_id], "category": "sample",
        })
    return places


def regional_places(
    features: dict,
    coords: dict[int, tuple[float, float]],
    index: dict[int, int],
    connected_nodes: set[int],
) -> list[dict]:
    longitude_scale = cos(radians(CAMPUS_CENTER[1]))
    candidates = sorted(connected_nodes)
    places = []
    for item in features["places"]:
        lon, lat = item["lon"], item["lat"]

        def offset_sq(node: int) -> float:
            x, y = coords[node]
            return ((x - lon) * longitude_scale) ** 2 + (y - lat) ** 2

        node = min(candidates, key=offset_sq)
        if offset_sq(node) ** 0.5 * 111195 > 180:
            continue
        places.append({**item, "node": index[node], "region": True})
    return places


def export_data(
    graph_path: Path, boundary_path: Path, features_path: Path, regional_features_path: Path,
) -> dict:
    graph = load_walk_graph(graph_path)
    campus = clip_walk_graph(graph, boundary_path)
    component = max(nx.strongly_connected_components(campus), key=len)
    boundary_document = read_json(boundary_path)
    boundary = boundary_document["geometry"]["coordinates"][0]
    features = read_json(features_path)
    region = read_json(regional_features_path)
    index = {osm_id: i for i, osm_id in enumerate(sorted(graph))}
    coords = {osm_id: xy(graph.nodes[osm_id]) for osm_id in index}
    nodes = [[osm_id, *coords[osm_id]] for osm_id in index]
    edges = []
    stairs = campus_stairs = 0
    for u, v, key, data in sorted(graph.edges(keys=True, data=True), key=lambda row: row[:3]):
        length = round(Decimal(str(data["length"])) * _MICROMETERS_PER_METER)
        kinds = highway_types(data)
        is_stairs = _is_stairs(kinds)
        inside = campus.has_edge(u, v, key)
        edges.append([
            index[u], index[v], length, int(is_stairs), int(inside),
            edge_path(data, coords[u]), "steps" if is_stairs else (kinds[0] if kinds else ""),
        ])
        stairs += is_stairs
        campus_stairs += is_stairs and inside
    buildings = [
        {"name": item["name"], "ring": item["ring"]}
        for item in features["buildings"]
    ]
    connected = next(nodes for nodes in nx.strongly_connected_components(graph) if SAMPLE_SOURCE in nodes)
    places = campus_places(features, coords, index, component)
    places.extend(regional_places(region, coords, index, connected))
    metadata = read_json(graph_path.with_suffix(".metadata.json"))
    width_km = metadata["distance_m"] * 2 / 1000
    if metadata["distance_type"] != "bbox":
        raise ValueError("주변 탐색 범위 표시에 사각형으로 수집한 그래프가 필요합니다.")
    return {
        "nodes": nodes,
        "edges": edges,
        "boundary": boundary,
        "places": places,
        "center": CAMPUS_CENTER,
        "coverageKm": width_km,
        "buildings": buildings,
        "sample": {"source": index[SAMPLE_SOURCE], "target": index[SAMPLE_TARGET]},
        "stats": {
            "nodeCount": len(nodes),
            "directedEdgeCount": len(edges),
            "stairEdgeCount": stairs,
            "campusNodeCount": len(campus),
            "campusEdgeCount": campus.number_of_edges(),
            "campusStairEdgeCount": campus_stairs,
            "buildingCount": len(buildings),
            "placeCount": len(places),
        },
        "attribution": "© OpenStreetMap contributors",
        "sources": {
            "license": features["license_url"],
            "campusBoundary": boundary_document["properties"]["source"],
            "campusFeatures": features["source"],
            "campusFeaturesRetrievedAt": features["downloaded_at"],
            "regionalFeaturesLicense": region.get("license_url"),
            "graphSha256": hashlib.sha256(graph_path.read_bytes()).hexdigest(),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=DEFAULT_SITE_GRAPH)
    parser.add_argument("--boundary", type=Path, default=DEFAULT_BOUNDARY)
    parser.add_argument("--features", type=Path, default=DEFAULT_FEATURES)
    parser.add_argument("--regional-features", type=Path, default=DEFAULT_REGIONAL_FEATURES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    payload = export_data(args.graph, args.boundary, args.features, args.regional_features)
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        "/* Generated by export_data.py. © OpenStreetMap contributors. */\n"
        f"globalThis.CAMPUS_DATA={data};\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{args.output} ({args.output.stat().st_size:,} bytes)\n{payload['stats']}")


if __name__ == "__main__":
    main()

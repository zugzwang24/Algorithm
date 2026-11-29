"""Load the saved OSM graph and restrict it to an optional campus boundary."""

from __future__ import annotations

import json
from pathlib import Path

import networkx as nx
from pyproj import CRS
from pyproj.exceptions import CRSError
from shapely import from_wkt
from shapely.geometry import LineString, shape
from shapely.prepared import prep


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_GRAPH = PROJECT_DIR / "data" / "ku_sejong_walk.graphml"
DEFAULT_BOUNDARY = PROJECT_DIR / "campus_boundary.geojson"


def load_walk_graph(graph_path: Path) -> nx.MultiDiGraph:
    """Read GraphML with integer OSM node IDs and intact parallel edges."""
    graph = nx.read_graphml(graph_path, node_type=int, force_multigraph=True)
    if not isinstance(graph, nx.MultiDiGraph):
        raise ValueError("방향이 있는 GraphML을 사용하세요.")
    try:
        crs = CRS.from_user_input(graph.graph.get("crs"))
    except CRSError as error:
        raise ValueError("그래프의 좌표계가 누락되었거나 유효하지 않습니다.") from error
    if not crs.equals(CRS.from_epsg(4326)):
        raise ValueError("EPSG:4326 좌표계의 보행 그래프를 사용하세요.")
    return graph


def clip_walk_graph(graph: nx.MultiDiGraph, boundary_path: Path) -> nx.MultiDiGraph:
    """Keep edges wholly covered by the polygon, including its boundary."""
    geometry = json.loads(boundary_path.read_text(encoding="utf-8"))
    if isinstance(geometry, dict) and geometry.get("type") == "Feature":
        geometry = geometry.get("geometry")
    if not isinstance(geometry, dict) or geometry.get("type") not in {
        "Polygon", "MultiPolygon"
    }:
        raise ValueError("캠퍼스 경계는 Polygon 또는 MultiPolygon GeoJSON이어야 합니다.")
    boundary = shape(geometry)
    if boundary.is_empty or not boundary.is_valid:
        raise ValueError("캠퍼스 경계 다각형이 비어 있거나 유효하지 않습니다.")
    prepared_boundary = prep(boundary)
    positions = {
        node: (float(data["x"]), float(data["y"]))
        for node, data in graph.nodes(data=True)
    }
    internal_edges = []
    for u, v, key, data in graph.edges(keys=True, data=True):
        geometry_wkt = data.get("geometry")
        line = from_wkt(geometry_wkt) if geometry_wkt else LineString(
            [positions[u], positions[v]]
        )
        if prepared_boundary.covers(line):
            internal_edges.append((u, v, key))
    return graph.edge_subgraph(internal_edges).copy()

"""다중 방향 그래프에서 Dijkstra/A* 탐색과 도로 유고 처리를 수행한다."""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from itertools import count
from time import perf_counter

import networkx as nx

EdgeId = tuple[int, int, int]  # (출발 정점, 도착 정점, 병렬 간선 key)


@dataclass
class RouteResult:
    found: bool
    nodes: list[int]
    edges: list[EdgeId]
    distance_m: float | None
    expanded_nodes: int
    relaxed_edges: int
    elapsed_ms: float


def great_circle_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """(경도, 위도) 좌표 사이의 대권거리. OSMnx와 같은 평균 지구 반지름."""
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    h = math.sin((lat2 - lat1) / 2) ** 2
    h += math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_009 * math.asin(math.sqrt(min(1.0, max(0.0, h))))


class Router:
    """EPSG:4326 좌표와 비음수 length(m)를 가진 MultiDiGraph를 사용한다.

    전처리에서 인접 리스트와 휴리스틱 배율을 한 번 구성한다.
    탐색 도중 blocked_edges만 건너뛰므로 원본 그래프는 변경하지 않는다.
    """

    def __init__(self, graph: nx.MultiDiGraph):
        if not isinstance(graph, nx.MultiDiGraph):
            raise ValueError("방향과 병렬 간선을 가진 MultiDiGraph가 필요합니다.")
        self.coordinates = {}
        self.adjacency = {node: [] for node in graph}
        for node, data in graph.nodes(data=True):
            x, y = float(data["x"]), float(data["y"])
            if not (math.isfinite(x) and math.isfinite(y) and -180 <= x <= 180 and -90 <= y <= 90):
                raise ValueError(f"정점 {node}: EPSG:4326 경도/위도 좌표가 필요합니다.")
            self.coordinates[node] = (x, y)

        # 모든 간선에서 scale * 직선거리 <= length가 되도록 보정한다.
        # 반올림되었거나 인위적인 길이가 있어도 A*가 남은 비용을 과대평가하지 않는다.
        scale = 1.0
        for u, v, key, data in graph.edges(keys=True, data=True):
            length = float(data["length"])
            if not math.isfinite(length) or length < 0:
                raise ValueError(f"간선 {(u, v, key)}의 length는 유한한 비음수여야 합니다.")
            self.adjacency[u].append((v, key, length))
            straight = great_circle_m(self.coordinates[u], self.coordinates[v])
            if straight > 0:
                scale = min(scale, length / straight)
        self.heuristic_scale = scale * (1 - 1e-12)
        for arcs in self.adjacency.values():
            arcs.sort(key=lambda arc: (arc[0], arc[1]))

    def dijkstra(
        self, source: int, target: int, blocked_edges: frozenset[EdgeId] = frozenset(),
    ) -> RouteResult:
        return self._search(source, target, blocked_edges, use_heuristic=False)

    def astar(
        self, source: int, target: int, blocked_edges: frozenset[EdgeId] = frozenset(),
    ) -> RouteResult:
        return self._search(source, target, blocked_edges, use_heuristic=True)

    def _search(self, source, target, blocked_edges, *, use_heuristic) -> RouteResult:
        if source not in self.coordinates or target not in self.coordinates:
            raise ValueError("출발점과 도착점은 그래프에 존재하는 정점이어야 합니다.")
        started = perf_counter()
        estimates = {}

        def heuristic(node):
            if not use_heuristic:
                return 0.0
            if node not in estimates:
                estimates[node] = self.heuristic_scale * great_circle_m(
                    self.coordinates[node], self.coordinates[target],
                )
            return estimates[node]

        distances = {source: 0.0}
        previous: dict[int, EdgeId] = {}
        sequence = count()
        # Dijkstra: priority=g, A*: priority=g+h. 동일 우선순위는 삽입 순서로 처리.
        queue = [(heuristic(source), next(sequence), 0.0, source)]
        expanded = relaxed = 0
        while queue:
            _, _, cost, node = heapq.heappop(queue)
            if cost != distances[node]:  # 더 짧은 경로가 발견된 오래된 항목
                continue
            expanded += 1
            if node == target:
                edges = []
                cursor = target
                while cursor != source:
                    edge = previous[cursor]
                    edges.append(edge)
                    cursor = edge[0]
                edges.reverse()
                return RouteResult(
                    True, [source] + [edge[1] for edge in edges], edges, cost,
                    expanded, relaxed, (perf_counter() - started) * 1000,
                )
            for neighbor, key, length in self.adjacency[node]:
                edge = (node, neighbor, key)
                if edge in blocked_edges:
                    continue
                candidate = cost + length
                if candidate < distances.get(neighbor, math.inf):
                    distances[neighbor] = candidate
                    previous[neighbor] = edge
                    relaxed += 1
                    heapq.heappush(queue, (
                        candidate + heuristic(neighbor), next(sequence), candidate, neighbor,
                    ))
        return RouteResult(False, [], [], None, expanded, relaxed, (perf_counter() - started) * 1000)


def edge_coordinates(graph: nx.MultiDiGraph, edge: EdgeId) -> tuple:
    """곡선이 있으면 전체 좌표열, 없으면 양끝 좌표를 사용한다."""
    u, v, key = edge
    geometry = graph[u][v][key].get("geometry")
    if geometry is not None:
        return tuple(geometry.coords)
    return ((graph.nodes[u]["x"], graph.nodes[u]["y"]), (graph.nodes[v]["x"], graph.nodes[v]["y"]))


def incident_edges(
    graph: nx.MultiDiGraph, selected: EdgeId, bidirectional: bool = True,
) -> frozenset[EdgeId]:
    """한 도로 구간을 폐쇄한다. 별개의 병렬 도로까지 함께 막지 않는다.

    반대 방향의 key는 다를 수 있다. osmid 집합과 전체 도로 모양이 같을 때만
    동일한 물리 구간의 역방향으로 간주한다. osmid가 없으면 선택 간선만 막는다.
    """
    u, v, key = selected
    if not graph.has_edge(u, v, key):
        raise ValueError(f"유고 간선이 그래프에 없습니다: {selected}")
    blocked = {selected}
    if not bidirectional:
        return frozenset(blocked)

    def osm_ids(data):
        value = data.get("osmid")
        if value is None:
            return frozenset()
        return frozenset(map(str, value if isinstance(value, (list, tuple, set)) else [value]))

    selected_ids = osm_ids(graph[u][v][key])
    coords = edge_coordinates(graph, selected)
    for reverse_key, data in graph.get_edge_data(v, u, default={}).items():
        if selected_ids and osm_ids(data) == selected_ids:
            reverse = (v, u, reverse_key)
            other_coords = edge_coordinates(graph, reverse)
            if coords == other_coords or coords == other_coords[::-1]:
                blocked.add(reverse)
    return frozenset(blocked)

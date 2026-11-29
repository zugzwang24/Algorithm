"""보행 거리와 계단 구간 길이를 함께 최소화하는 경로 탐색."""

from __future__ import annotations

from ast import literal_eval
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from heapq import heappop, heappush
from itertools import count
from math import inf
from time import perf_counter_ns

import networkx as nx

from routing import EdgeId


_MICROMETERS_PER_METER = 1_000_000


@dataclass
class ParetoRoute:
    distance_m: float
    stairs_m: float
    nodes: list[int]
    edges: list[EdgeId]


@dataclass
class ParetoResult:
    routes: list[ParetoRoute]
    expanded_labels: int
    elapsed_ms: float


@dataclass(slots=True)
class _Label:
    node: int
    distance: int
    stairs: int
    previous: tuple[_Label, EdgeId] | None = None

    def to_route(self) -> ParetoRoute:
        edges = []
        label = self
        while label.previous is not None:
            label, edge = label.previous
            edges.append(edge)
        edges.reverse()
        return ParetoRoute(
            distance_m=self.distance / _MICROMETERS_PER_METER,
            stairs_m=self.stairs / _MICROMETERS_PER_METER,
            nodes=[label.node] + [edge[1] for edge in edges],
            edges=edges,
        )


def _is_stairs(highway: str | list[str] | None) -> bool:
    # NetworkX GraphML 로더는 태그 목록을 문자열로 반환한다.
    if isinstance(highway, str) and highway.startswith("["):
        highway = literal_eval(highway)
    if isinstance(highway, (list, tuple, set)):
        return "steps" in highway
    return highway == "steps"


class ParetoRouter:
    """거리와 계단 길이의 비지배 비용 조합마다 경로 하나를 반환한다."""

    def __init__(self, graph: nx.MultiDiGraph):
        if not isinstance(graph, nx.MultiDiGraph):
            raise ValueError("방향과 병렬 간선을 가진 MultiDiGraph가 필요합니다.")
        self._adjacency: dict[int, list[tuple[EdgeId, int, int]]] = {
            node: [] for node in graph
        }
        for u, v, key, data in graph.edges(keys=True, data=True):
            edge = (u, v, key)
            try:
                meters = Decimal(str(data["length"]))
            except (KeyError, InvalidOperation) as error:
                raise ValueError(f"간선 {edge}: 올바른 length가 필요합니다.") from error
            if not meters.is_finite() or meters < 0:
                raise ValueError(f"간선 {edge}: length는 유한한 비음수여야 합니다.")
            # 정수로 누적해 같은 비용의 수치 오차가 별도 절충안으로 잡히지 않게 한다.
            distance = round(meters * _MICROMETERS_PER_METER)
            stairs = distance if _is_stairs(data.get("highway")) else 0
            self._adjacency[u].append((edge, distance, stairs))

    def search(self, source: int, target: int) -> ParetoResult:
        if source not in self._adjacency or target not in self._adjacency:
            raise ValueError("출발점과 도착점은 그래프에 존재하는 정점이어야 합니다.")
        started = perf_counter_ns()
        sequence = count()
        queue = [(0, 0, next(sequence), _Label(source, 0, 0))]
        best_stairs: dict[int, int] = {}
        routes = []
        expanded = 0

        while queue:
            distance, stairs, _, label = heappop(queue)
            goal_stairs = best_stairs.get(target, inf)
            # 이미 꺼낸 라벨은 거리가 더 짧거나 같다. 계단도 더 적으면
            # 현재 라벨의 모든 연장이 같은 정점에서 출발하는 대안에 지배된다.
            if stairs >= goal_stairs or stairs >= best_stairs.get(label.node, inf):
                continue
            best_stairs[label.node] = stairs
            expanded += 1
            if label.node == target:
                routes.append(label.to_route())
                if stairs == 0:
                    break
                continue

            for edge, edge_distance, edge_stairs in self._adjacency[label.node]:
                neighbor = edge[1]
                next_stairs = stairs + edge_stairs
                if next_stairs >= goal_stairs or next_stairs >= best_stairs.get(neighbor, inf):
                    continue
                next_distance = distance + edge_distance
                candidate = _Label(neighbor, next_distance, next_stairs, (label, edge))
                heappush(queue, (next_distance, next_stairs, next(sequence), candidate))

        return ParetoResult(routes, expanded, (perf_counter_ns() - started) / 1_000_000)

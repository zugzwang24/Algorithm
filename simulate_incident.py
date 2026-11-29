"""저장된 보행망의 기존 최단 경로에 유고 하나를 발생시키고 재탐색한다."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from dataclasses import asdict
from pathlib import Path

import networkx as nx
import osmnx as ox
from pyproj import CRS

from routing import RouteResult, Router, incident_edges

PROJECT_DIR = Path(__file__).resolve().parent


def agree(first: RouteResult, second: RouteResult) -> None:
    """두 알고리즘은 경로가 달라도 도달 가능 여부와 최단 비용이 같아야 한다."""
    if first.found != second.found or (
        first.found and not math.isclose(first.distance_m, second.distance_m, rel_tol=1e-10, abs_tol=1e-6)
    ):
        raise RuntimeError("Dijkstra와 A*의 최단 경로 비용이 일치하지 않습니다.")


def simulate(
    graph: nx.MultiDiGraph, *, seed: int = 42, source: int | None = None,
    target: int | None = None, bidirectional: bool = True,
) -> dict:
    rng = random.Random(seed)
    if (source is None) != (target is None):
        raise ValueError("출발점과 도착점을 함께 지정하세요.")
    if source is None:
        # 방향까지 고려해 유고 전에는 서로 도달할 수 있는 출발점/도착점을 선택한다.
        components = list(nx.strongly_connected_components(graph))
        if not components:
            raise ValueError("그래프가 비어 있습니다.")
        component = max(components, key=lambda nodes: (len(nodes), -min(nodes)))
        if len(component) < 2:
            raise ValueError("자동 선택할 연결된 정점 쌍이 없습니다. 출발점/도착점을 직접 지정하세요.")
        source, target = rng.sample(sorted(component), 2)
    if source == target:
        raise ValueError("유고 시뮬레이션은 서로 다른 출발점과 도착점이 필요합니다.")

    router = Router(graph)
    before = {"dijkstra": router.dijkstra(source, target), "astar": router.astar(source, target)}
    agree(before["dijkstra"], before["astar"])
    if not before["dijkstra"].found:
        raise ValueError("유고 발생 전부터 두 지점 사이에 경로가 없습니다.")

    # 유고가 실제 기존 경로에 영향을 주도록 경로 위 간선 중 균등 무작위 선택.
    selected = rng.choice(before["dijkstra"].edges)
    blocked = incident_edges(graph, selected, bidirectional=bidirectional)
    after = {
        "dijkstra": router.dijkstra(source, target, blocked),
        "astar": router.astar(source, target, blocked),
    }
    agree(after["dijkstra"], after["astar"])
    delta = None
    if after["dijkstra"].found:
        delta = after["dijkstra"].distance_m - before["dijkstra"].distance_m
        if delta < -1e-6:
            raise RuntimeError("도로를 폐쇄한 후 경로 비용이 감소했습니다.")
        delta = max(0.0, delta)
    for result in after.values():
        if blocked.intersection(result.edges):
            raise RuntimeError("유고 간선을 통과하는 경로가 반환되었습니다.")

    return {
        "seed": seed, "source": source, "target": target,
        "incident": {
            "type": "closure", "selection_scope": "baseline_dijkstra_route",
            "selected_edge": selected, "blocked_edges": sorted(blocked),
            "bidirectional": bidirectional,
        },
        "heuristic_scale": router.heuristic_scale,
        "before": {name: asdict(result) for name, result in before.items()},
        "after": {name: asdict(result) for name, result in after.items()},
        "detour_extra_m": delta,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=PROJECT_DIR / "data/ku_sejong_walk.graphml")
    parser.add_argument("--seed", type=int, default=42, help="동일한 시나리오 재현용 난수 시드")
    parser.add_argument("--source", type=int, help="출발 OSM 정점 ID (--target과 함께 사용)")
    parser.add_argument("--target", type=int, help="도착 OSM 정점 ID (--source와 함께 사용)")
    parser.add_argument("--directed-only", action="store_true", help="역방향을 제외하고 방향 간선 1개만 폐쇄")
    parser.add_argument("--output", type=Path, default=PROJECT_DIR / "data/incident_result.json")
    parser.add_argument("--overwrite", action="store_true", help="기존 결과 JSON 덮어쓰기")
    args = parser.parse_args()
    args.graph = args.graph.expanduser().resolve()
    args.output = args.output.expanduser().resolve()
    if (args.source is None) != (args.target is None):
        parser.error("--source와 --target을 함께 지정하세요.")
    if args.output.suffix.lower() != ".json":
        parser.error("--output은 .json 파일이어야 합니다.")
    if args.output.exists() and not args.overwrite:
        parser.error("결과 파일이 이미 있습니다. --overwrite 또는 다른 --output을 지정하세요.")
    if not args.graph.is_file():
        parser.error(f"그래프가 없습니다. download_walk_graph.py를 먼저 실행하세요: {args.graph}")

    graph = ox.io.load_graphml(args.graph)
    if not CRS(graph.graph["crs"]).equals(CRS("EPSG:4326")):
        parser.error("EPSG:4326 좌표계의 보행 그래프를 사용하세요.")
    try:
        report = simulate(
            graph, seed=args.seed, source=args.source, target=args.target,
            bidirectional=not args.directed_only,
        )
    except ValueError as error:
        parser.error(str(error))
    report["graph_file"] = str(args.graph)
    report["graph_sha256"] = hashlib.sha256(args.graph.read_bytes()).hexdigest()
    report["node_count"] = graph.number_of_nodes()
    report["directed_edge_count"] = graph.number_of_edges()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    print(f"출발 {report['source']} → 도착 {report['target']} / seed={args.seed}")
    print(f"유고 도로: {report['incident']['selected_edge']}")
    print(f"차단된 방향 간선: {report['incident']['blocked_edges']}")
    print("단계     알고리즘       거리(m)    확장 정점    실행(ms)")
    for stage, label in (("before", "유고 전"), ("after", "유고 후")):
        for name, result in report[stage].items():
            distance = f"{result['distance_m']:.2f}" if result["found"] else "경로 없음"
            print(f"{label:8} {name:9} {distance:>10} {result['expanded_nodes']:>10} {result['elapsed_ms']:>11.3f}")
    extra = report["detour_extra_m"]
    print(f"우회 추가 거리: {extra:.2f}m" if extra is not None else "유고 후 도착점에 도달할 수 없습니다.")
    print(f"결과: {args.output}")


if __name__ == "__main__":
    main()

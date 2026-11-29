"""같은 출발·도착 쌍으로 캠퍼스 내부와 전체 그래프의 파레토 탐색을 비교한다."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import random
from collections import Counter
from pathlib import Path
from statistics import median
from xml.etree.ElementTree import ParseError

import networkx as nx
import shapely

from campus_graph import DEFAULT_BOUNDARY, DEFAULT_GRAPH, clip_walk_graph, load_walk_graph
from pareto_routing import ParetoResult, ParetoRouter


DEFAULT_OUTPUT = DEFAULT_GRAPH.with_name("pareto_benchmark.json")
SCOPES = ("campus", "full")


def choose_pairs(
    campus: nx.MultiDiGraph, pair_count: int, seed: int,
) -> tuple[list[tuple[int, int]], int]:
    """표본은 양쪽 범위에서 시작 전부터 도달 가능한 서로 다른 방향 정점 쌍이다."""
    component = max(
        nx.strongly_connected_components(campus),
        key=lambda nodes: (len(nodes), -min(nodes)),
        default=set(),
    )
    nodes = sorted(component)
    availability = len(nodes) * (len(nodes) - 1)
    if not 1 <= pair_count <= availability:
        raise ValueError(f"가장 큰 캠퍼스 강연결 요소에서 선택할 수 있는 쌍은 최대 {availability:,}개입니다.")
    rng = random.Random(seed)
    pairs = set()
    while len(pairs) < pair_count:
        source, target = rng.sample(nodes, 2)
        pairs.add((source, target))
    return sorted(pairs), len(nodes)


def route_costs(result: ParetoResult) -> list[tuple[float, float]]:
    return sorted((route.distance_m, route.stairs_m) for route in result.routes)


def benchmark_pair(
    routers: dict[str, ParetoRouter], source: int, target: int, index: int, repeats: int,
) -> dict:
    samples: dict[str, list[ParetoResult]] = {scope: [] for scope in SCOPES}
    for repeat in range(repeats):
        order = SCOPES if (index + repeat) % 2 == 0 else SCOPES[::-1]
        for scope in order:
            samples[scope].append(routers[scope].search(source, target))

    results = {}
    for scope, runs in samples.items():
        first = runs[0]
        costs = route_costs(first)
        if not costs:
            raise RuntimeError(f"강연결 요소에서 선택한 {source} → {target}의 경로가 없습니다.")
        if any(
            route_costs(run) != costs or run.expanded_labels != first.expanded_labels
            for run in runs[1:]
        ):
            raise RuntimeError(f"{source} → {target}의 탐색 결과가 반복 실행 중 달라졌습니다.")
        results[scope] = {
            "route_count": len(costs),
            "route_costs_m": costs,
            "expanded_labels": first.expanded_labels,
            "median_elapsed_ms": median(run.elapsed_ms for run in runs),
        }
    return {
        "source": source,
        "target": target,
        **results,
        "same_frontier": results["campus"]["route_costs_m"] == results["full"]["route_costs_m"],
    }


def p95(values: list[float]) -> float:
    """정렬된 표본 중 순위 ceil(0.95 × 표본 수)의 값을 반환한다."""
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def summarize_scope(graph: nx.MultiDiGraph, results: list[dict], scope: str) -> dict:
    times = [pair[scope]["median_elapsed_ms"] for pair in results]
    labels = [pair[scope]["expanded_labels"] for pair in results]
    route_counts = Counter(pair[scope]["route_count"] for pair in results)
    pair_count = len(results)
    total_route_count = sum(count * frequency for count, frequency in route_counts.items())
    multi_route_pairs = sum(frequency for count, frequency in route_counts.items() if count > 1)
    return {
        "nodes": graph.number_of_nodes(),
        "directed_edges": graph.number_of_edges(),
        "median_elapsed_ms": median(times),
        "p95_elapsed_ms": p95(times),
        "median_expanded_labels": median(labels),
        "p95_expanded_labels": p95(labels),
        "total_route_count": total_route_count,
        "mean_route_count": total_route_count / pair_count,
        "route_count_distribution": dict(sorted(route_counts.items())),
        "multi_route_pairs": multi_route_pairs,
        "multi_route_fraction": multi_route_pairs / pair_count,
    }


def run_benchmark(graph_path: Path, boundary_path: Path, *, pairs: int, seed: int, repeats: int) -> dict:
    if repeats < 1:
        raise ValueError("반복 횟수는 1 이상이어야 합니다.")
    full = load_walk_graph(graph_path)
    campus = clip_walk_graph(full, boundary_path)
    sample, component_size = choose_pairs(campus, pairs, seed)
    graphs = {"campus": campus, "full": full}
    routers = {scope: ParetoRouter(graph) for scope, graph in graphs.items()}
    for scope in SCOPES:
        routers[scope].search(*sample[0])
    results = [
        benchmark_pair(routers, source, target, index, repeats)
        for index, (source, target) in enumerate(sample)
    ]
    frontier_matches = sum(pair["same_frontier"] for pair in results)
    return {
        "inputs": {
            "graph": str(graph_path),
            "graph_sha256": hashlib.sha256(graph_path.read_bytes()).hexdigest(),
            "campus_boundary": str(boundary_path),
            "campus_boundary_sha256": hashlib.sha256(boundary_path.read_bytes()).hexdigest(),
        },
        "parameters": {
            "seed": seed,
            "ordered_pairs": len(sample),
            "repetitions_per_pair_and_scope": repeats,
            "warmup_queries_per_scope": 1,
            "campus_largest_scc_nodes": component_size,
            "route_cost_order": ["distance_m", "stairs_m"],
            "p95_method": "nearest_rank",
        },
        "environment": {
            "python": platform.python_version(),
            "networkx": nx.__version__,
            "shapely": shapely.__version__,
        },
        "measurement": {
            "elapsed_ms": "Per-pair median of timed ParetoRouter.search calls; excludes graph loading, boundary clipping, router construction and warm-up.",
            "benchmark_order": "Sorted (source, target) pairs; scope order alternates by pair index and repetition index.",
            "campus_scope": "Only edges with full geometry covered by the campus polygon; keep the original directional edges and their keys.",
        },
        "scopes": {scope: summarize_scope(graphs[scope], results, scope) for scope in SCOPES},
        "paired": {
            "same_frontier_pairs": frontier_matches,
            "different_frontier_pairs": len(results) - frontier_matches,
        },
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH, help="입력 GraphML")
    parser.add_argument("--boundary", type=Path, default=DEFAULT_BOUNDARY, help="캠퍼스 경계 GeoJSON")
    parser.add_argument("--pairs", type=int, default=200, help="서로 다른 방향 정점 쌍의 수 (기본 200)")
    parser.add_argument("--seed", type=int, default=42, help="정점 쌍 표본의 난수 시드 (기본 42)")
    parser.add_argument("--repeats", type=int, default=5, help="쌍과 범위별 반복 횟수 (기본 5)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="결과 JSON 경로")
    parser.add_argument("--overwrite", action="store_true", help="기존 결과 JSON 덮어쓰기")
    args = parser.parse_args()
    graph_path, boundary_path, output = (
        path.expanduser().resolve() for path in (args.graph, args.boundary, args.output)
    )
    if output.suffix.lower() != ".json" or output in {graph_path, boundary_path}:
        parser.error("--output에 입력 파일과 다른 .json 경로를 지정하세요.")
    if output.exists() and not args.overwrite:
        parser.error("결과 파일이 이미 있습니다. --overwrite 또는 다른 --output을 지정하세요.")
    try:
        report = run_benchmark(
            graph_path, boundary_path, pairs=args.pairs, seed=args.seed, repeats=args.repeats
        )
        payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w" if args.overwrite else "x", encoding="utf-8") as file:
            file.write(payload + "\n")
    except (OSError, ValueError, ParseError, nx.NetworkXError, shapely.errors.ShapelyError) as error:
        parser.error(str(error))
    for scope, label in (("campus", "교내"), ("full", "전체 수집 범위")):
        metrics = report["scopes"][scope]
        print(
            f"{label}: 정점 {metrics['nodes']:,}개 / 방향 간선 {metrics['directed_edges']:,}개 / "
            f"경로 {metrics['total_route_count']:,}개(복수 경로 {metrics['multi_route_pairs']:,}쌍) / "
            f"중앙값 {metrics['median_elapsed_ms']:.3f}ms / p95 {metrics['p95_elapsed_ms']:.3f}ms"
        )
    print(f"두 범위의 비용 벡터가 다른 쌍: {report['paired']['different_frontier_pairs']:,}개")
    print(f"결과: {output}")


if __name__ == "__main__":
    main()

"""출발·도착 OSM 정점 사이에서 거리와 계단 길이의 절충 경로를 출력한다."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from xml.etree.ElementTree import ParseError

import networkx as nx
from shapely.errors import ShapelyError

from campus_graph import DEFAULT_BOUNDARY, DEFAULT_GRAPH, clip_walk_graph, load_walk_graph
from pareto_routing import ParetoRouter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=int, required=True, help="출발 OSM 정점 ID")
    parser.add_argument("--target", type=int, required=True, help="도착 OSM 정점 ID")
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH, help="입력 GraphML")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--campus-only", action="store_const", dest="boundary",
                       const=DEFAULT_BOUNDARY, help="고려대 세종캠퍼스 내부만 사용")
    scope.add_argument("--boundary", type=Path, help="직접 지정한 GeoJSON 경계 내부만 사용")
    args = parser.parse_args()

    try:
        graph = load_walk_graph(args.graph)
        if args.boundary is not None:
            graph = clip_walk_graph(graph, args.boundary)
        result = ParetoRouter(graph).search(args.source, args.target)
    except (OSError, ValueError, ParseError, nx.NetworkXError, ShapelyError) as error:
        parser.error(str(error))

    report = {"source": args.source, "target": args.target, **asdict(result)}
    print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()

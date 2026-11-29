"""고려대학교 세종캠퍼스 주변 OSM 보행망을 GraphML로 저장한다."""

from __future__ import annotations

import argparse
import json
import math
import platform
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
import osmnx as ox


PROJECT_DIR = Path(__file__).resolve().parent
# 대학 부지의 Nominatim 대표 좌표. 특정 출입구의 좌표는 아니다.
# https://www.openstreetmap.org/way/227115256
DEFAULT_CENTER = (36.6105229, 127.2887154)  # (위도, 경도), EPSG:4326
DEFAULT_OUTPUT = PROJECT_DIR / "data" / "ku_sejong_walk.graphml"

# 원본에 존재하는 태그만 보존한다. 없는 값은 추정하지 않는다.
NODE_TAGS = ["highway", "barrier", "entrance", "access", "foot", "wheelchair"]
WAY_TAGS = [
    "highway", "name", "access", "foot", "surface", "smoothness", "incline",
    "wheelchair", "lit", "sidewalk", "steps", "step_count", "ramp",
    "bridge", "tunnel", "layer",
]


def positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("0보다 큰 정수를 입력하세요.")
    return number


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--center", nargs=2, type=float, metavar=("LAT", "LON"),
        default=DEFAULT_CENTER, help="수집 중심 위도 경도 (기본: 고려대 세종캠퍼스)",
    )
    parser.add_argument(
        "--dist", type=positive_int, default=1500,
        help="중심에서 동서남북 각 방향 거리(m). 기본 1500: 약 3km × 3km 사각형",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="GraphML 저장 경로")
    parser.add_argument("--no-cache", action="store_true", help="캐시를 사용하지 않고 새로 요청")
    parser.add_argument("--overwrite", action="store_true", help="기존 출력 파일 덮어쓰기")
    args = parser.parse_args()
    lat, lon = args.center
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 < lat < 90 and -180 <= lon <= 180):
        parser.error("--center는 올바른 위도(-90~90), 경도(-180~180) 순서로 입력하세요.")
    args.output = args.output.expanduser().resolve()
    if args.output.suffix.lower() != ".graphml":
        parser.error("--output의 확장자는 .graphml이어야 합니다.")
    for path in (args.output, args.output.with_suffix(".metadata.json")):
        if path.exists() and not args.overwrite:
            parser.error(f"이미 존재하는 파일: {path}\n다른 --output 또는 --overwrite를 사용하세요.")
    return args


def download_walk_graph(
    center: tuple[float, float], dist: int, *, use_cache: bool = True,
) -> nx.MultiDiGraph:
    """보행 그래프를 수집하고, 곡선의 길이와 중요한 태그를 보존해 단순화한다."""
    ox.settings.use_cache = use_cache
    ox.settings.cache_folder = PROJECT_DIR / ".cache" / "osmnx"
    ox.settings.log_console = True
    ox.settings.requests_timeout = 180
    ox.settings.useful_tags_node = list(dict.fromkeys(ox.settings.useful_tags_node + NODE_TAGS))
    ox.settings.useful_tags_way = list(dict.fromkeys(ox.settings.useful_tags_way + WAY_TAGS))

    # walk 필터를 사용한다. retain_all=True로 분리된 작은 보행망도 수집한다.
    # dist_type='bbox'는 원형 반경이나 보행거리 제한이 아닌 사각형 범위다.
    graph = ox.graph.graph_from_point(
        center, dist=dist, dist_type="bbox", network_type="walk",
        simplify=False, retain_all=True, truncate_by_edge=False,
    )
    # 교차로 외에도 출입구/차단시설/횡단보도와 도로 속성이 바뀌는 지점을 남긴다.
    # length는 원래 구간들의 합, geometry는 원래 곡선으로 보존된다.
    graph = ox.simplification.simplify_graph(
        graph, node_attrs_include=NODE_TAGS, edge_attrs_differ=WAY_TAGS,
        remove_rings=False,
    )
    if graph.number_of_edges() == 0:
        raise ValueError("수집 범위에 보행 간선이 없습니다. 중심 좌표 또는 --dist를 확인하세요.")
    for u, v, key, data in graph.edges(keys=True, data=True):
        length = float(data["length"])
        if not math.isfinite(length) or length < 0:
            raise ValueError(f"유효하지 않은 간선 길이: {(u, v, key)} = {length}")
    return graph


def save_graph(
    graph: nx.MultiDiGraph, output: Path, center: tuple[float, float], dist: int,
    *, use_cache: bool,
) -> dict:
    """오프라인에서 재사용할 그래프와 실행 메타데이터를 저장한다."""
    output.parent.mkdir(parents=True, exist_ok=True)
    component_sizes = sorted((len(c) for c in nx.weakly_connected_components(graph)), reverse=True)
    metadata = {
        "name": "고려대학교 세종캠퍼스 주변 보행망" if center == DEFAULT_CENTER else "사용자 지정 영역 보행망",
        "saved_at_utc": datetime.now(timezone.utc).isoformat(),
        "center_lat_lon": list(center),
        "distance_m": dist,
        "distance_type": "bbox",
        "network_type": "walk",
        "retain_all": True,
        "cache_enabled": use_cache,
        "node_attrs_include": NODE_TAGS,
        "edge_attrs_differ": WAY_TAGS,
        "remove_rings": False,
        "crs": str(graph.graph["crs"]),
        "node_count": graph.number_of_nodes(),
        "directed_edge_count": graph.number_of_edges(),
        "weak_component_count": len(component_sizes),
        "weak_component_sizes": component_sizes,
        "python_version": platform.python_version(),
        "osmnx_version": ox.__version__,
        "networkx_version": nx.__version__,
        "attribution": "© OpenStreetMap contributors",
        "license_url": "https://www.openstreetmap.org/copyright",
    }
    graph.graph["attribution"] = metadata["attribution"]
    graph.graph["license_url"] = metadata["license_url"]
    ox.io.save_graphml(graph, filepath=output)
    output.with_suffix(".metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    return metadata


def main() -> None:
    args = parse_args()
    center = tuple(args.center)
    print(f"중심: {center} / 사각형 범위: 동서남북 각각 {args.dist:,}m", flush=True)
    graph = download_walk_graph(center, args.dist, use_cache=not args.no_cache)
    metadata = save_graph(graph, args.output, center, args.dist, use_cache=not args.no_cache)
    print(f"\n그래프: {args.output}")
    print(f"메타데이터: {args.output.with_suffix('.metadata.json')}")
    print(f"정점 {metadata['node_count']:,}개 / 방향 간선 {metadata['directed_edge_count']:,}개")
    print(f"분리된 연결 요소 {metadata['weak_component_count']:,}개")


if __name__ == "__main__":
    main()

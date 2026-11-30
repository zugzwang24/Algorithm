"""Read mapped passenger-car tolls from the OSM extract used by the road graph."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


ROAD_PROFILES = ("min-time", "motorway-preferred", "toll-free")
MOTORWAY_CLASSES = {"motorway", "motorway_link"}
NON_MOTORWAY_TIME_FACTOR = 1.5
TOLL_CLASSES = ("toll:motorcar", "toll:motor_vehicle", "toll:vehicle", "toll")
TOLL_KEYS = tuple(
    f"{key}{direction}{conditional}"
    for key in TOLL_CLASSES
    for direction in ("", ":forward", ":backward")
    for conditional in ("", ":conditional")
)
YES = {"yes", "true", "1"}
NO = {"no", "false", "0"}
CHARGED_CONDITION = re.compile(r"(?:^|;)\s*(?:yes|true|1)\s*@")


@dataclass(frozen=True)
class TollIndex:
    forward_ways: frozenset[int]
    backward_ways: frozenset[int]
    payment_nodes: frozenset[int]

    def marks_arc(self, way_id: int, u: int, v: int, *, forward: bool) -> bool:
        ways = self.forward_ways if forward else self.backward_ways
        return way_id in ways or u in self.payment_nodes or v in self.payment_nodes


def _toll_status(tags, direction: str) -> bool | None:
    for key in TOLL_CLASSES:
        for tag in (f"{key}:{direction}", key):
            conditional = tags.get(f"{tag}:conditional", "")
            if CHARGED_CONDITION.search(conditional.lower()):
                return True
            value = tags.get(tag, "").strip().lower()
            if value in YES:
                return True
            if value in NO:
                return False
    return None


def load_toll_index(pbf_path: str | Path) -> TollIndex:
    """Use OSM paid ways and toll booths/gantries, conservatively avoiding possible conditional tolls."""
    import osmium

    forward_ways = set()
    backward_ways = set()
    ways = osmium.FileProcessor(str(pbf_path), osmium.osm.WAY).with_filter(osmium.filter.KeyFilter(*TOLL_KEYS))
    for way in ways:
        if not way.tags.get("highway"):
            continue
        if _toll_status(way.tags, "forward"):
            forward_ways.add(way.id)
        if _toll_status(way.tags, "backward"):
            backward_ways.add(way.id)

    payment_nodes = set()
    nodes = osmium.FileProcessor(str(pbf_path), osmium.osm.NODE).with_filter(osmium.filter.KeyFilter("barrier", "highway"))
    for node in nodes:
        tags = node.tags
        if tags.get("barrier") == "toll_booth" or tags.get("highway") == "toll_gantry":
            if any(_toll_status(tags, direction) is not False for direction in ("forward", "backward")):
                payment_nodes.add(node.id)
    return TollIndex(frozenset(forward_ways), frozenset(backward_ways), frozenset(payment_nodes))

"""Index the saved time and charging-cost experiment for the map UI."""

from __future__ import annotations

import json
from pathlib import Path


RESULTS_NAME = "multistop-time-price-comparison.json"
NETWORK_NAMES = ("multistop-existing-networks.json", "multistop-regional-network.json")
DEFAULT_JOURNEY = "regional/regional-seoul-busan"


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _points(network: dict, trip: dict, stations: dict) -> dict:
    points = {}
    for node, station in network["stations"].items():
        station_id = str(station.get("stationId", node))
        if location := stations.get(station_id):
            points[node] = {**location, "label": station["name"], "stationId": station_id}

    source = network["source"]
    endpoints = source.get("endpointSnappedCoordinates", source.get("endpointCoordinates", {}))
    for end in ("origin", "destination"):
        node = trip[end]
        coordinates = endpoints.get(node, source.get(f"{end}Coordinates"))
        if coordinates is not None:
            lat, lon = coordinates
            points[node] = {"lat": lat, "lon": lon, "label": trip[f"{end}Name"]}
    return points


class TradeoffResults:
    def __init__(self, directory: Path, stations: list[dict]):
        results = _read_json(directory / RESULTS_NAME)
        self.settings = results["settings"]
        self._journeys = {}
        self._scenarios = {}
        candidate_points = {}
        locations = {str(station["id"]): {"lat": station["lat"], "lon": station["lon"]} for station in stations}

        for name in NETWORK_NAMES:
            for network in _read_json(directory / name)["networks"]:
                for trip in network["trips"]:
                    candidate_points[(name, network["id"], trip["id"])] = _points(network, trip, locations)

        for case in results["cases"]:
            journey_id = f'{case["networkId"]}/{case["tripId"]}'
            coordinates = candidate_points[(case["dataset"], case["networkId"], case["tripId"])]
            if journey_id not in self._journeys:
                self._journeys[journey_id] = {
                    "id": journey_id,
                    **{field: case[field] for field in ("originName", "destinationName", "category")},
                    "socLevels": [],
                }
            soc = case["socPercent"]
            if (journey_id, soc) in self._scenarios:
                raise ValueError(f"Duplicate tradeoff result for {journey_id} at {soc}%")
            self._journeys[journey_id]["socLevels"].append(soc)
            nodes = dict.fromkeys(
                node
                for scenario in case["scenarios"]
                for plan in scenario["plans"].values() if plan is not None
                for node in plan["nodes"]
            )
            if not nodes:
                nodes = coordinates.keys()
            self._scenarios[journey_id, soc] = (case["scenarios"], {
                node: coordinates[node] for node in nodes if node in coordinates
            })

        if not self._journeys:
            raise ValueError("No saved tradeoff journeys")
        for journey in self._journeys.values():
            journey["socLevels"].sort()

    def catalog(self) -> dict:
        default = self._journeys.get(DEFAULT_JOURNEY) or next(iter(self._journeys.values()))
        levels = default["socLevels"]
        seeds = self.settings["scenarios"]
        return {
            "settings": self.settings,
            "journeys": list(self._journeys.values()),
            "defaultJourneyId": default["id"],
            "defaultSocPercent": 13 if 13 in levels else levels[0],
            "defaultSeed": 3 if 3 in seeds else seeds[0],
        }

    def scenarios(self, journey_id: str, soc: int) -> dict:
        scenarios, points = self._scenarios[journey_id, soc]
        journey = self._journeys[journey_id]
        return {
            "journey": {key: journey[key] for key in ("id", "originName", "destinationName", "category")},
            "socPercent": soc,
            "scenarios": scenarios,
            "points": points,
        }

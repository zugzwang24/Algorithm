"""Find a directed, energy-bounded fallback from one mapped charging site to another."""

from contextlib import closing
from dataclasses import replace
from functools import lru_cache
import math
import sqlite3

from route_engine import RoadGraph, VEHICLE_PROFILES, aerial_m


MAX_CANDIDATES = 6
MAX_ROAD_M = 20_000
MAX_EXPANSIONS_PER_CANDIDATE = 7_500


def _point(row):
    return float(row["snap_latitude"]), float(row["snap_longitude"])


def _anchored_side(row, side):
    entries = [int(row[k]) for k in ("u", "v") if row["enter_from_" + k] == "1"]
    if side is not None and side not in entries:
        return False, None
    if row["allow_turnaround"] == "1":
        return bool(entries), None  # leaving directions do not depend on arrival side
    if side is not None:
        return True, side
    return (True, entries[0]) if len(entries) == 1 else (False, None)


def _nonzero_arcs(anchor):
    # An endpoint with a zero-length connector has no incoming segment in
    # RoadGraph. Do not use it to infer an unobserved turn for a fallback.
    use_u = anchor.length_m * anchor.fraction > 0.001
    use_v = anchor.length_m * (1 - anchor.fraction) > 0.001
    return replace(anchor, enter_u=anchor.enter_u and use_u, exit_u=anchor.exit_u and use_u,
                   enter_v=anchor.enter_v and use_v, exit_v=anchor.exit_v and use_v)


def _witness(router, graph, station_id, entry_side):
    rows = router._anchors
    row = rows[station_id]
    a = _nonzero_arcs(graph.station_anchor(row))
    if not tuple(a.departure_arcs(entry_side)):
        return None, True
    # Different station IDs sharing exactly the same snapped location are
    # not evidence of a physically separate fallback. '공용' is the snapshot
    # usage code; actual opening hours and occupancy are unknown.
    nearby = []
    for other, target in rows.items():
        if other == station_id or target["usage"] != "공용" or _point(row) == _point(target):
            continue
        lower = aerial_m(a.point, _point(target))
        if lower <= MAX_ROAD_M:
            nearby.append((lower, other, target))
    nearby.sort(key=lambda item: (item[0], item[1]))
    best = None
    limited = len(nearby) > MAX_CANDIDATES
    for lower, other, target in nearby[:MAX_CANDIDATES]:
        if best is not None and lower > best["modelDistanceM"]:
            break
        b = _nonzero_arcs(graph.station_anchor(target))
        if not tuple(b.arrival_arcs()):
            limited = True
            continue
        graph.remaining = MAX_EXPANSIONS_PER_CANDIDATE
        graph.truncated = False
        path = graph.search(a, b, MAX_ROAD_M, nearest=True, leave_side=entry_side)
        limited |= graph.truncated
        if path is None or path.metres <= 0.001:
            continue
        # Include both facility-to-anchor gaps as an energy allowance. No
        # claim is made about an unmapped parking lot or charger availability.
        model_m = path.metres + float(row["distance_m"]) + float(target["distance_m"])
        if best is None or model_m < best["modelDistanceM"]:
            best = {"backupStationId": other, "backupName": target["station_name"],
                    "roadDistanceM": path.metres, "modelDistanceM": model_m}
    return best, limited


@lru_cache(maxsize=1024)
def _cached_witness(router, station_id, entry_side):
    with closing(sqlite3.connect(router.graph_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        return _witness(router, RoadGraph(conn), station_id, entry_side)


def backup_result(router, params):
    """No waiting-time data are consumed. 'unconfirmed' never means 'closed'."""
    def one(k, default=None):
        values = params.get(k, [default])
        if len(values) != 1 or values[0] in ("", None):
            raise ValueError(f"유효한 {k} 값 하나가 필요합니다.")
        return values[0]

    def num(k, low, high, default=None):
        value = float(one(k, default))
        if not low <= value <= high:  # also rejects NaN and infinity
            raise ValueError(f"{k} 값이 허용 범위를 벗어났습니다.")
        return value

    source = one("stationId")
    if source not in router._anchors:
        raise ValueError("자동 연결된 충전소 ID가 필요합니다.")
    profile = VEHICLE_PROFILES.get(one("vehicleProfile", "ray-ev"))
    if profile is None:
        raise ValueError("지원하지 않는 차량입니다.")
    battery = profile.battery_kwh or num("batteryKwh", 1, 300)
    soc = num("socPercent", 0, 100)
    reserve = num("reservePercent", 0, 100, 5)
    supplied = int(one("entrySide")) if "entrySide" in params else None
    permitted, side = _anchored_side(router._anchors[source], supplied)
    result = {"stationId": source, "status": "unconfirmed", "backupStationId": None, "backupName": None,
              "roadDistanceM": None, "modelDistanceM": None, "requiredSocPercent": None,
              "socPercent": soc, "reservePercent": reserve, "searchLimited": False}
    if not permitted:
        return {**result, "reason": "entry-direction-unconfirmed"}
    if soc <= reserve:
        return {**result, "reason": "no-energy-above-reserve"}
    best, limited = _cached_witness(router, source, side)
    result["searchLimited"] = limited
    if best is None:
        return {**result, "reason": "no-witness-in-search-scope"}
    required = reserve + best["modelDistanceM"] * profile.energy_per_m * 100 / battery
    # Comparing rounded UP required SOC can only reject a marginal route.
    threshold = math.ceil(required * 10000) / 10000
    result.update(requiredSocPercent=threshold, roadDistanceM=round(best["roadDistanceM"], 2),
                  modelDistanceM=round(best["modelDistanceM"], 2))
    if soc < threshold:
        return {**result, "reason": "confirmed-path-exceeds-budget"}
    return {**result, "status": "reachable", "reason": "directed-path-with-reserve",
            "backupStationId": best["backupStationId"], "backupName": best["backupName"]}

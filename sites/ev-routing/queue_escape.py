"""Verify an onward journey through a backup before a car joins the first station's queue."""

from contextlib import closing
from dataclasses import replace
from functools import lru_cache
import sqlite3

from route_engine import DrivingOption, RESERVE, RoadGraph
from queue_backup import _anchored_side, _nonzero_arcs, _point


def _unconfirmed(reason):
    return {"status": "unconfirmed", "reason": reason}


@lru_cache(maxsize=256)
def arrival_escape(router, station_id, entry_side, backup_station_id, soc_percent,
                   reserve_percent, vehicle, capacity, destination):
    """Start on the matched station anchor; no energy is bought at the first station.

    Only return a plan if both the directed approach and the trip after charging
    at the backup have witnesses. A failed bounded search is not proof of absence.
    """
    if (station_id == backup_station_id or station_id not in router._anchors
            or backup_station_id not in router._anchors):
        return _unconfirmed("distinct-matched-site-required")
    if not 0 <= reserve_percent <= soc_percent <= 100 or capacity <= 0:
        return _unconfirmed("insufficient-reserve")
    site = next(s for s in router.stations if s["id"] == backup_station_id)
    row, target = router._anchors[station_id], router._anchors[backup_station_id]
    if target["usage"] != "공용" or _point(row) == _point(target):
        return _unconfirmed("no-distinct-public-site")
    permitted, entry_side = _anchored_side(row, entry_side)
    if not permitted:
        return _unconfirmed("unknown-entry-side")
    energy = capacity * soc_percent / 100
    reserve = capacity * reserve_percent / 100
    per_m = vehicle.energy_per_m
    limit = (energy - reserve) / per_m
    destination_reserve = capacity * RESERVE
    onward_limit = (capacity - destination_reserve) / per_m
    # Off-road access is unobserved. Use the same energy allowances as the
    # fallback witness and approximate their traversal time at 10 km/h.
    enter_allowance = float(row["distance_m"]) + float(target["distance_m"])
    exit_allowance = float(target["distance_m"])
    if enter_allowance > limit or exit_allowance > onward_limit:
        return _unconfirmed("insufficient-reserve")
    plans = []
    with closing(sqlite3.connect(router.graph_path.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        graph = RoadGraph(con)
        a = _nonzero_arcs(graph.station_anchor(row))
        b = _nonzero_arcs(graph.station_anchor(target))
        if not tuple(a.departure_arcs(entry_side)):
            return _unconfirmed("no-permitted-exit")
        dest = graph.snap(destination)
        for approach in b.arrival_arcs():
            if not tuple(b.departure_arcs(approach.node)):
                continue
            first = graph.search(a, b, limit - enter_allowance, leave_side=entry_side, enter_side=approach.node, nearest=True)
            if first is None:
                continue
            first = replace(first, metres=first.metres + enter_allowance, seconds=first.seconds + 0.36 * enter_allowance)
            left = energy - first.metres * per_m
            if left < reserve:
                continue
            last = graph.search(b, dest, onward_limit - exit_allowance, leave_side=first.entry_side)
            if last is None:
                last = graph.search(b, dest, onward_limit - exit_allowance, leave_side=first.entry_side, nearest=True)
            if last is None:
                continue
            last = replace(last, metres=last.metres + exit_allowance, seconds=last.seconds + 0.36 * exit_allowance)
            needed = last.metres * per_m + destination_reserve
            if needed > capacity:
                continue
            charge = max(0.0, needed - left)
            # This fallback specifically compares charging at the backup vs charging here.
            # Direct travel is already an eligible choice in the earlier road search.
            if charge == 0:
                continue
            seconds = charge * 3600 / vehicle.charge_power_kw(site["powerKw"])
            plans.append(DrivingOption(first, last, site, charge, seconds))
        if not plans:
            return _unconfirmed("search-limited" if graph.truncated else "no-complete-plan-confirmed")
    best = min(plans, key=lambda p: p.seconds + p.charge_seconds)
    return {"status": "reachable", "option": router._result("time", best, capacity, energy, None, vehicle)}

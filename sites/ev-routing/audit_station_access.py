"""Audit nationwide access evidence and measure route sensitivity to station eligibility."""

import argparse
import csv
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

import osmium

from match_chargers import EXPLICIT_PUBLIC_ACCESS
from multi_stop_optimizer import optimize_incremental
from route_engine import aerial_m
from run_multi_stop_benchmark import benchmark_inputs

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parents[1] / "data/ev"
EXPERIMENTS = ROOT / "experiments"
PROVINCE = {"서울": "서울특별시", "부산": "부산광역시", "충남": "충청남도", "경남": "경상남도"}


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def inside(point, polygon):
    """Ray casting in local lon/lat coordinates for a simple OSM parking way."""
    x, y = point
    hit = False
    for a, b in zip(polygon, polygon[1:]):
        if (a[1] > y) != (b[1] > y):
            edge = (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]
            if x < edge:
                hit = not hit
    return hit


def examine_parking(review, sites, db, pbf, candidates):
    locations = {}
    for row in review:
        r = db.execute(
            "SELECT lon,lat,access,name FROM charging_pois WHERE osm_type=? AND osm_id=?",
            (row["poi_type"], int(row["poi_id"])),
        ).fetchone()
        if r:
            locations[row["station_id"]] = r
    # Join independent map feature types (charging POI and closed parking way).
    # Exclude area multipolygons/areas with holes from the promotion screen.
    processor = (
        osmium.FileProcessor(str(pbf))
        .with_locations()
        .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
        .with_filter(osmium.filter.TagFilter(("amenity", "parking")))
    )
    polygons = defaultdict(list)
    n = 0
    for way in processor:
        if len(way.nodes) < 4 or not way.is_closed():
            continue
        try:
            points = [(a.lon, a.lat) for a in way.nodes]
        except osmium.InvalidLocationError:
            continue
        n += 1
        x = tuple(z[0] for z in points)
        y = tuple(z[1] for z in points)
        box = (min(x), min(y), max(x), max(y))
        for id, (lon, lat, _, _) in locations.items():
            if box[0] <= lon <= box[2] and box[1] <= lat <= box[3] and inside((lon, lat), points):
                polygons[id].append(
                    (
                        way.id,
                        way.tags.get("access", ""),
                        way.tags.get(
                            "motorcar",
                            way.tags.get("motor_vehicle", way.tags.get("vehicle", way.tags.get("access", ""))),
                        ),
                        way.tags.get("name", ""),
                        points,
                    )
                )
    results = []
    for id, (lon, lat, access, pname) in locations.items():
        site = sites[id]
        packed = []
        eligible = set()
        for oid, pa, car_access, pn, ring in polygons[id]:
            public = pa in EXPLICIT_PUBLIC_ACCESS and car_access in EXPLICIT_PUBLIC_ACCESS
            site_in = inside((float(site["longitude"]), float(site["latitude"])), ring)
            valid = []
            for c in candidates[id]:
                if c["highway"] != "service" or c["service"] not in {"parking_aisle", "driveway"}:
                    continue
                if c["status"] == "unmatched" or c["access"] not in EXPLICIT_PUBLIC_ACCESS | {""}:
                    continue
                if not (
                    (c["enter_from_u"] == c["exit_to_v"] == "1") or (c["enter_from_v"] == c["exit_to_u"] == "1")
                ):
                    continue
                if not c["snap_longitude"] or not c["snap_latitude"]:
                    continue
                q = (float(c["snap_longitude"]), float(c["snap_latitude"]))
                if not inside(q, ring) or aerial_m((q[1], q[0]), (lat, lon)) > 35:
                    continue
                valid.append(c["way_id"])
                if public and site_in and access in EXPLICIT_PUBLIC_ACCESS | {""}:
                    eligible.add(c["way_id"])
            packed.append(
                {
                    "osmParkingWay": oid,
                    "parkingAccess": pa,
                    "motorcarAccess": car_access,
                    "containsKepcoPoint": site_in,
                    "directedPublicServiceWaysNearPoi": sorted(set(valid)),
                }
            )
        # Eligibility is diagnostic. Competing/ambiguous/restricted sites should remain pending.
        passes = len(eligible) == 1 and site["reason"] not in {
            "multiple_plausible_vehicle_entrances",
            "facility_access_unverified",
        }
        results.append(
            {
                "stationId": id,
                "name": site["station_name"],
                "reason": site["reason"],
                "osmChargingPoi": str(site["poi_id"]),
                "poiAccess": access,
                "nearbyParking": packed,
                "qualifiesForDirectedParkingRecheck": passes,
            }
        )
    return {
        "closedParkingWaysInspected": n,
        "publicReviewedWithMatchedOsmPoi": len(review),
        "chargingPoiInsideParkingWay": sum(bool(r["nearbyParking"]) for r in results),
        "qualifiesForDirectedParkingRecheck": sum(r["qualifiesForDirectedParkingRecheck"] for r in results),
        "reviewedEvidence": results,
        "scope": "Public-coded pending stations with matched charging POI. Examines closed OSM parking ways, explicit public access, same-area site point and a nearby directed service aisle. Area relations and field access not verified.",
    }


def sensitivity(network_path, sites):
    regimes = {
        "allMatched": lambda r: True,
        "publicUseCode": lambda r: r["usage"] == "공용",
        "publicAndClose": lambda r: r["usage"] == "공용"
        and (r["method"].startswith("osm_charging") or float(r["distance_m"]) <= 10),
        "osmChargePoiOnly": lambda r: r["usage"] == "공용" and r["method"].startswith("osm_charging"),
    }
    count = {r: Counter() for r in regimes}
    traces = []
    excluded = {}
    eligibility = {
        r: {id for id, site in sites.items() if site["status"] == "matched" and func(site)}
        for r, func in regimes.items()
    }
    for case, problem in benchmark_inputs([network_path]):
        allstations = set(problem["stations"])
        prepared = {}
        for regime, allowed in eligibility.items():
            removed = allstations - allowed
            excluded.setdefault(case["networkId"], {})[regime] = {
                "retainedSites": len(allstations - removed),
                "omittedIds": sorted(removed),
            }
            prepared[regime] = {
                **problem,
                "stations": {s: t for s, t in problem["stations"].items() if s in allowed},
                "legs": [l for l in problem["legs"] if l["from"] not in removed and l["to"] not in removed],
            }
        for seed in (None, *range(1, 11)):
            times = {}
            for regime, p in prepared.items():
                result = optimize_incremental(p, seed=seed)
                time = result["totalSeconds"] if result["available"] else None
                times[regime] = time
                g = count[regime]
                g["total"] += 1
                g["feasible"] += int(time is not None)
                baseline = times["allMatched"]
                if time is not None and baseline is not None:
                    if time + 0.011 < baseline:
                        raise ValueError("Restricting sites improved the optimum")
                    g["slowerThanBaseline"] += int(time > baseline + 0.011)
                if time is None and baseline is not None:
                    g["lostFeasible"] += 1
            traces.append(
                {
                    "trip": case["tripId"],
                    "soc": case["socPercent"],
                    "seed": seed,
                    "secondsByEvidenceFilter": times,
                }
            )
    return {
        "scope": "12 landmark directions, 13/25/45 percent, no wait and ten seeds. Disallow charging and access via removed station anchors. Common road alternatives and fixed-power reference model.",
        "filters": {
            "allMatched": "Original automatic links",
            "publicUseCode": "Historical KEPCO public usage code plus automatic link",
            "publicAndClose": "Public usage code and an OSM charging-POI match or at most 10 m from the proposed driveway (diagnostic threshold)",
            "osmChargePoiOnly": "Public usage and automatic OSM charging-POI linkage",
        },
        "eligibleNationwide": {s: len(v) for s, v in eligibility.items()},
        "candidateSiteCounts": excluded,
        "outcomes": count,
        "cases": traces,
    }


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--data", type=Path, default=DATA)
    arg.add_argument("--networks", type=Path, default=EXPERIMENTS / "multistop-landmark-networks.json")
    arg.add_argument("--output", type=Path, default=EXPERIMENTS / "station-access-audit.json")
    args = arg.parse_args()
    processed = args.data / "processed"
    rows = read_csv(processed / "station-connections.csv")
    sites = {r["station_id"]: r for r in rows}
    review = [r for r in rows if r["status"] == "review" and r["usage"] == "공용" and r["poi_id"]]
    ids = {r["station_id"] for r in review}
    candidates = defaultdict(list)
    with (processed / "station-connection-candidates.csv").open(encoding="utf-8-sig", newline="") as f:
        for c in csv.DictReader(f):
            if c["station_id"] in ids:
                candidates[c["station_id"]].append(c)
    counts = Counter()
    status_reasons = defaultdict(Counter)
    public = defaultdict(Counter)
    province = defaultdict(Counter)
    for r in rows:
        status = r["status"]
        counts[status] += 1
        status_reasons[status][r["reason"] or r["method"]] += 1
        public[status][r["usage"]] += 1
        area = r["station_address"].split()[0]
        province[PROVINCE.get(area, area)][status] += 1
    with closing(
        sqlite3.connect((processed / "road-graph.sqlite").resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        parking = examine_parking(
            review, sites, db, args.data / "raw/osm/south-korea-261128.osm.pbf", candidates
        )
    output = {
        "nationalStatus": counts,
        "byStatusReason": status_reasons,
        "byUsage": public,
        "byProvince": province,
        "parkingCrossCheck": parking,
        "routeSensitivity": sensitivity(args.networks, sites),
    }
    args.output.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    print(
        json.dumps(
            {
                k: parking[k]
                for k in (
                    "closedParkingWaysInspected",
                    "publicReviewedWithMatchedOsmPoi",
                    "chargingPoiInsideParkingWay",
                    "qualifiesForDirectedParkingRecheck",
                )
            }
        )
    )
    print(json.dumps(output["routeSensitivity"]["outcomes"]))


if __name__ == "__main__":
    main()

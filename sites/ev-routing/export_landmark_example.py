"""Export measured road geometry for the Busan Station to Bulguksa public parking example."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from build_landmark_networks import CORRIDORS, DATA, OUTPUT, road_legs
from route_engine import EVRouter, RoadGraph

EXAMPLE = Path(__file__).resolve().parent / "experiments/busan-bulguksa-road-traces.geojson"


def export_example(data, network_file, geojson):
    network = next(n for n in json.loads(network_file.read_text("utf8"))["networks"] if n["id"] == "east-coast")
    matching = [l for l in network["legs"] if l["from"] == "busan" and l["to"] == "2516"]
    coords = network["source"]["coordinates"]
    router = EVRouter(data)
    features = []
    with closing(sqlite3.connect(router.graph_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        graph = RoadGraph(db)
        anchors = {
            "busan": graph.snap(tuple(coords["busan"])),
            "2516": graph.station_anchor(router._anchors["2516"]),
        }

        def save(pair, policy, metrics, node_ids):
            if policy not in ("minimum time", "light distance penalty"):
                return
            record = next(leg for leg in matching if policy in leg["roadObjectives"])
            if (record["distanceKm"], record["driveSeconds"]) != metrics:
                raise ValueError("Trace did not reproduce published benchmark costs")
            nodes = list(node_ids)
            points = {}
            for off in range(0, len(nodes), 500):
                chunk = nodes[off : off + 500]
                q = ",".join("?" for _ in chunk)
                for node, lon, lat in db.execute("SELECT id,lon,lat FROM nodes WHERE id IN (" + q + ")", chunk):
                    points[node] = [lon, lat]
            path = [
                list(reversed(anchors["busan"].point)),
                *[points[n] for n in nodes],
                list(reversed(anchors["2516"].point)),
            ]
            features.append(
                {
                    "type": "Feature",
                    "properties": {
                        "origin": "Busan Station",
                        "destination": "Bulguksa Parking",
                        "kepcoStationId": "2516",
                        "kepcoChargerId": "6770",
                        "objective": policy,
                        "distanceKm": metrics[0],
                        "driveSeconds": metrics[1],
                    },
                    "geometry": {"type": "LineString", "coordinates": path},
                }
            )

        road_legs(
            db,
            graph,
            anchors,
            CORRIDORS["east-coast"]["bounds"],
            trace_pairs={("busan", "2516")},
            trace_sink=save,
        )
    if len(features) != 2:
        raise ValueError("Expected both road traces")
    geojson.parent.mkdir(parents=True, exist_ok=True)
    geojson.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "source": "OpenStreetMap contributors, 2026-11-28 Geofabrik South Korea extract; KEPCO site 2516",
                "features": features,
            },
            separators=(",", ":"),
        ),
        encoding="utf8",
    )


def render_map(geojson, png, data):
    import math
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection

    features = json.loads(geojson.read_text("utf8"))["features"]
    xmin, xmax, ymin, ymax = 128.983, 129.415, 35.080, 35.820
    bg = "#F4EEE3"
    green = "#1B6048"
    rust = "#AD673F"
    ink = "#173E32"
    gray = "#68776C"
    fig = plt.figure(figsize=(10.4, 5.50), facecolor=bg)
    ax = fig.add_axes([0.015, 0.065, 0.50, 0.88], facecolor="#F4F1E9")
    with closing(sqlite3.connect((data / "road-graph.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for classes, color, width in [
            (("primary", "primary_link"), "#DDD8CD", 0.38),
            (("motorway", "trunk", "trunk_link", "motorway_link"), "#CBCABD", 0.57),
        ]:
            cond = ",".join("?" for _ in classes)
            rows = db.execute(
                """
               SELECT a.lon,a.lat,b.lon,b.lat
               FROM segment_index i CROSS JOIN segments s JOIN nodes a ON a.id=s.u JOIN nodes b ON b.id=s.v
               WHERE i.id=s.id AND i.min_lon<? AND i.max_lon>? AND i.min_lat<? AND i.max_lat>?
               AND s.highway IN (""" + cond + ")",
                (xmax, xmin, ymax, ymin, *classes),
            )
            lines = [[(x, y), (xx, yy)] for x, y, xx, yy in rows]
            ax.add_collection(LineCollection(lines, color=color, linewidth=width, zorder=1))
    for f, color, width, style, z in [(features[0], rust, 3.2, "-", 2), (features[1], green, 2.4, "--", 3)]:
        xs, ys = zip(*f["geometry"]["coordinates"])
        ax.plot(xs, ys, color=color, lw=width, linestyle=style, zorder=z)
    origin = features[0]["geometry"]["coordinates"][0]
    dest = features[0]["geometry"]["coordinates"][-1]
    ax.scatter(
        [origin[0], dest[0]], [origin[1], dest[1]], s=36, facecolor=bg, edgecolor=ink, linewidth=1.8, zorder=5
    )
    for pt, label, dx, dy in [(origin, "Busan Station", 6, 1), (dest, "Bulguksa Parking", 5, 3)]:
        ax.annotate(
            label,
            xy=pt,
            xytext=(dx, dy),
            textcoords="offset points",
            color=ink,
            weight="bold",
            fontsize=9.7,
            bbox=dict(boxstyle="round,pad=.12", facecolor=bg, edgecolor="none", alpha=0.88),
            zorder=6,
        )
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect(1 / math.cos(math.radians(35.4)))
    ax.set_xticks([])
    ax.set_yticks([])
    [sp.set_visible(False) for sp in ax.spines.values()]
    title = {"fontfamily": "Georgia", "color": ink}
    sans = {"fontfamily": "Arial", "color": gray}
    fig.text(
        0.49,
        0.86,
        "Busan Station to\nBulguksa Parking",
        fontsize=27,
        fontweight="bold",
        ha="left",
        va="center",
        **title,
    )
    fig.text(0.49, 0.715, "KEPCO site 2516  ·  50 kW charger", fontsize=13, **sans)
    for ypos, f, color, tag, shape in [
        (0.59, features[0], rust, "Fastest road", "solid"),
        (0.37, features[1], green, "Lower-energy alternative", "dashed"),
    ]:
        props = f["properties"]
        sec = round(props["driveSeconds"])
        fig.text(0.49, ypos, tag, fontsize=15, weight="bold", color=color, fontfamily="Arial")
        fig.text(
            0.49,
            ypos - 0.077,
            f"{props['distanceKm']:.2f} km    {sec//60} min {sec%60:02d} s",
            fontsize=17,
            color=ink,
            fontfamily="Arial",
        )
    fig.text(
        0.49,
        0.17,
        "At 50% charge, the modeled Ray EV can\ncover 89.76 km before reaching 0%.",
        fontsize=13,
        **sans,
    )
    fig.text(
        0.04,
        0.032,
        "Road traces and basemap  © OpenStreetMap contributors  ·  KEPCO public charging data",
        fontsize=8.5,
        **sans,
    )
    png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(png, dpi=165, facecolor=bg)
    plt.close(fig)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--networks", type=Path, default=OUTPUT)
    p.add_argument("--geojson", type=Path, default=EXAMPLE)
    p.add_argument("--png", type=Path)
    p.add_argument("--reuse-geometry", action="store_true")
    args = p.parse_args()
    if not args.reuse_geometry:
        export_example(args.data, args.networks, args.geojson)
    if args.png:
        render_map(args.geojson, args.png, args.data)

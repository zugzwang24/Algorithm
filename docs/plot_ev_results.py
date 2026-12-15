"""Redraw the README figures from C3's archived experiments.

Run from any directory with Python 3.11+, Pillow and Arial or DejaVu Sans.
EV_FONT and EV_FONT_BOLD may point to custom TrueType or OpenType fonts.
"""

import json
import os
import sys
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from statistics import mean, median

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
EV = HERE.parent / "sites" / "ev-routing"
sys.path.insert(0, str(EV))
from multi_stop_optimizer import optimize_incremental  # noqa: E402
from run_landmark_nearest import EXPERIMENTS, benchmark_inputs, compare  # noqa: E402

WIDTH, SCALE = 1080, 2
INK, MUTED, RULE = "#142D42", "#455E72", "#D9E2E8"
BLUE, GREEN, AMBER = "#26558C", "#007864", "#F0AD45"


def load(name):
    return json.loads((EXPERIMENTS / (name + ".json")).read_text(encoding="utf-8"))


@lru_cache(None)
def font(size, bold):
    user_font = os.getenv("EV_FONT_BOLD" if bold else "EV_FONT") or os.getenv("EV_FONT")
    mac_arial = "Arial Bold.ttf" if bold else "Arial.ttf"
    for path in (user_font, "arialbd.ttf" if bold else "arial.ttf",
                 "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
                 f"/System/Library/Fonts/Supplemental/{mac_arial}"):
        if path:
            try:
                return ImageFont.truetype(path, size * SCALE)
            except OSError:
                pass
    raise RuntimeError("Set EV_FONT and EV_FONT_BOLD to TrueType or OpenType font files.")


class Figure:
    def __init__(self, height, title, subtitle):
        self.im = Image.new("RGB", (WIDTH * SCALE, height * SCALE), "white")
        self.draw = ImageDraw.Draw(self.im)
        self.text(36, 42, title, 30, bold=True)
        self.text(36, 83, subtitle, 19, MUTED)
        self.box(36, 112, WIDTH-36, 113, RULE)

    def box(self, x1, y1, x2, y2, color):
        if x2 > x1:
            self.draw.rectangle(tuple(round(x * SCALE) for x in (x1, y1, x2, y2)), fill=color)

    def text(self, x, y, label, size=20, color=INK, bold=False, align="l"):
        self.draw.text((x * SCALE, y * SCALE), str(label), font=font(size, bold),
                       fill=color, anchor=align + "m")

    def legend(self, y, items):
        x = WIDTH - 36
        for label, color in reversed(items):
            x -= 22 + font(18, False).getlength(label) / SCALE
            self.box(x, y-7, x+14, y+7, color)
            self.text(x+22, y, label, 18, MUTED)
            x -= 24

    def save(self, name):
        (HERE / "images").mkdir(exist_ok=True)
        self.im.save(HERE / "images" / (name + ".png"), optimize=True)


def hms(seconds):
    hours, s = divmod(round(seconds), 3600)
    return f"{hours}:{s//60:02}:{s%60:02}"


def nearest():
    # Reconstruct driving, waiting and charging times for each ranked stop
    # using the archived road alternatives to and from that stop.
    data = load("landmark-nearest-comparison")
    def example(row):
        return row["tripId"] == "southwest-gwangju-daejeon" and row["socPercent"] == 25
    row = next(c for c in data["cases"] if example(c) and c["seed"] == 4)
    p = next(p for c, p in benchmark_inputs([EXPERIMENTS / row["dataset"]]) if example(c))
    match = compare(p, row["seed"])
    assert all(row[k] == v for k, v in match.items())
    model = {k: data["settings"][k] for k in
             ("chargeArrivalReservePercent", "chargingCurve", "socStepPercent")}
    plans = []
    for policy in ("nearest", "fastest"):
        site, = [k for k, s in p["stations"].items() if s["name"] == row[policy]]
        pairs = {(p["origin"], site), (site, p["destination"])}
        legs = [leg for leg in p["legs"] if (leg["from"], leg["to"]) in pairs]
        plan = optimize_incremental({**p, "legs": legs, "batteryModel": model},
                                    max_stops=1, seed=row["seed"])
        plans.append(plan)
    a, b = plans
    assert abs(a["totalSeconds"] - b["totalSeconds"] - row["gapSeconds"]) < .02
    assert a["steps"][1]["charge"]["energyKwh"] == b["steps"][1]["charge"]["energyKwh"]
    energy = a["steps"][1]["charge"]["energyKwh"]
    sites = {"5905": "Usan-dong Public Parking Lot No. 3", "5192": "Jangseong Sports Complex"}
    fig = Figure(412, "Gwangju Songjeong Station to Daejeon Station",
                 f"{row['socPercent']}% initial charge   /   Seed {row['seed']}   /   {energy:.3f} kWh added per route")
    fig.legend(83, [("Driving", BLUE), ("Waiting", AMBER), ("Charging", GREEN)])
    for j, plan in enumerate(plans):
        y = 145 + j*115
        stop = plan["steps"][1]["charge"]
        fig.text(36, y, ("Nearest station", "Fastest route")[j], 20, bold=True)
        fig.text(237, y, sites[stop["stationId"]], 19, MUTED)
        fig.text(1044, y, hms(plan["totalSeconds"]), 24, bold=True, align="r")
        x = 36
        for key, color in zip(("driveSeconds", "waitSeconds", "chargeSeconds"), (BLUE, AMBER, GREEN)):
            length = plan[key] / 60 * (1008 / 250)
            fig.box(x, y+26, x+length, y+64, color)
            if length:
                fig.text(x+length/2, y+44, round(plan[key]/60), 19,
                         INK if color == AMBER else "white", True, "m")
            x += length
    fig.text(36, 373, "Bars show rounded minutes. Totals on the right show full trip times (h:mm:ss).", 17, MUTED)
    fig.text(1044, 373, hms(row["gapSeconds"])+" saved", 22, GREEN, True, "r")
    fig.save("ev-nearest")


def search_cost():
    data = load("battery-sensitivity-landmarks")
    cases = [r["algorithms"] for r in data["cases"] if r["model"] == "reserveTaper"
             and r["powerScenario"] == "source" and r["algorithms"]["dijkstra"]["count"] >= 2]
    assert len(cases) == data["summary"]["reserveTaper/source"]["timing"]["multi"]["n"]
    names = ("astar", "incremental")
    times = [median(median(r[n]["wallNs"]) for r in cases)/1e6 for n in names]
    generated, expanded = [[sum(r[n][k] for r in cases) for n in names]
                           for k in ("candidates", "expanded")]
    fig = Figure(439, "A* search cost on multi-stop trips",
                 f"{len(cases)} cases   /   1 percentage point per step   /   5% reserve at chargers   /   Charge tapering")
    fig.legend(42, [("Standard A*", BLUE), ("Incremental charging A*", GREEN)])
    for i, (title, values) in enumerate([("Median search time", times), ("Candidates generated", generated),
                                         ("States expanded", expanded)]):
        y = 159 + i*95
        fig.text(36, y+15, title, 19, bold=True)
        for j, v in enumerate(values):
            bar_y = y + j*31
            fig.box(294, bar_y-10, 294+565*v/max(values), bar_y+10, (BLUE, GREEN)[j])
            fig.text(1044, bar_y, f"{v:.2f} ms" if i == 0 else f"{v:,}", 20,
                     (BLUE, GREEN)[j], True, "r")
    fig.text(36, 412, "Each pair of bars uses its own scale starting at zero. Counts are totals across all cases.", 17, MUTED)
    fig.save("ev-search-cost")


def grid():
    rows = load("landmark-tenth-grid-comparison")["cases"]
    fig = Figure(380, "How smaller charge steps affect trip and search times",
                 f"Incremental charging A*   /   {len(rows)} cases   /   Baseline step of 1 percentage point (pp)")
    fig.text(36, 151, "Charge step", 19, bold=True)
    fig.text(195, 151, "Mean trip time saved (s)", 19, GREEN, True)
    fig.text(652, 151, "Median search time (ms)", 19, BLUE, True)
    fig.box(615, 138, 616, 345, RULE)
    for i, step in enumerate(("1", "0.5", "0.1")):
        y = 204 + i*62
        savings = float(mean(Fraction(r["grids"]["1"]["time"]) -
                             Fraction(r["grids"][step]["time"]) for r in rows))
        ms = median(median(r["grids"][step]["wallMs"]) for r in rows)
        fig.text(36, y, step+" pp", 21, bold=True)
        for x, val, limit, color in ((195, savings, 50, GREEN), (652, ms, 70, BLUE)):
            fig.box(x, y-12, x+298*val/limit, y+12, color)
            fig.text(x+377, y, f"{val:.2f}", 20, color, True, "r")
    fig.save("ev-grid")


def queues():
    data = load("queue-policy-finish")
    fig = Figure(499, "Time saved by replanning every 2 minutes",
                 "Trip time with the original plan minus trip time with replanning (min:sec)   /   Seeds 01–10")
    fig.legend(42, [("Earlier (+)", GREEN), ("Later (−)", "#AB4026")])
    labels = {"seoul-gocheok": "Seoul to Gocheok", "busan-haeundae": "Busan to Haeundae",
              "daejeon-airport": "Daejeon to Cheongju Airport"}
    models = ("Independent", "Persistent")
    route_x = 56 + max(font(18, True).getlength(t) for t in models) / SCALE
    start = route_x + 16 + max(font(16, True).getlength(t) for t in labels.values()) / SCALE
    step = (WIDTH - 36 - start + 4) / 10
    cell_width = step - 4
    value_size = 16
    while value_size > 10 and font(value_size, True).getlength("+00:00") > (cell_width - 5) * SCALE:
        value_size -= 1
    for i in range(10):
        fig.text(start + i*step + cell_width/2, 143, f"{i+1:02}", 17, MUTED, True, "m")
    fig.text(36, 143, "Queue model", 17, MUTED, True)
    fig.text(route_x, 143, "Trip", 17, MUTED, True)
    for j, model in enumerate(("independent", "persistent")):
        for i, journey in enumerate(data["journeys"]):
            y = 187 + j*151 + i*45
            if not i:
                fig.text(36, y+45, models[j], 18, bold=True)
            fig.text(route_x, y, labels[journey["id"]], 16, bold=True)
            values = {r["seed"]: round(r["savedSeconds"]) for r in journey["runs"] if r["model"] == model}
            for k in range(10):
                v, x = values[k+1], start + k*step
                m, s = divmod(abs(v), 60)
                bg, color = ("#EDF1F4", MUTED)
                if v:
                    bg, color = (GREEN, "white") if v > 0 else ("#AB4026", "white")
                fig.box(x, y-20, x+cell_width, y+20, bg)
                label = ("+" if v>0 else "−")+f"{m}:{s:02}" if v else "0"
                fig.text(x+cell_width/2, y, label, value_size, color, True, "m")
    fig.box(36, 307, 1044, 308, RULE)
    fig.text(36, 471, "A zero means the difference in arrival times rounds to zero seconds.", 17, MUTED)
    fig.save("ev-queues")


if __name__ == "__main__":
    nearest()
    search_cost()
    grid()
    queues()

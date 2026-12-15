"""Redraw the README figures from C3's archived experiments.

Run from any directory with Python 3.11+, Pillow and a Korean font.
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
    weight = "Bold" if bold else "Regular"
    for path in (user_font, "malgunbd.ttf" if bold else "malgun.ttf",
                 f"NotoSansCJK-{weight}.ttc", f"NotoSansKR-{weight}.ttf",
                 "/System/Library/Fonts/AppleSDGothicNeo.ttc"):
        if path:
            try:
                index = 1 if path.startswith("NotoSansCJK") else 0
                return ImageFont.truetype(path, size * SCALE, index=index)
            except OSError:
                pass
    raise RuntimeError("Set EV_FONT and EV_FONT_BOLD to Korean font files.")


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

    def legend(self, x, y, label, color):
        self.box(x, y-7, x+14, y+7, color)
        self.text(x+22, y, label, 18, MUTED)

    def save(self, name):
        (HERE / "images").mkdir(exist_ok=True)
        self.im.save(HERE / "images" / (name + ".png"), optimize=True)


def hms(seconds):
    hours, s = divmod(round(seconds), 3600)
    return f"{hours}:{s//60:02}:{s%60:02}"


def nearest():
    # Use the published site ranking. Replay only the two retained road legs
    # for each site to recover the drive / wait / charge breakdown behind the gap.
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
    fig = Figure(412, "광주송정역 → 대전역", f"출발 잔량 25%   /   시드 4   /   두 경로 모두 {energy:.3f} kWh 충전")
    for j, label in enumerate(("주행", "대기", "충전")):
        fig.legend(740 + 106*j, 42, label, (BLUE, AMBER, GREEN)[j])
    for j, plan in enumerate(plans):
        y = 145 + j*115
        stop = plan["steps"][1]["charge"]
        fig.text(36, y, ("가까운 곳 우선", "총시간 최소")[j], 20, bold=True)
        fig.text(208, y, stop["name"], 19, MUTED)
        fig.text(1044, y, hms(plan["totalSeconds"]), 24, bold=True, align="r")
        x = 36
        for key, color in zip(("driveSeconds", "waitSeconds", "chargeSeconds"), (BLUE, AMBER, GREEN)):
            length = plan[key] / 60 * (1008 / 250)
            fig.box(x, y+26, x+length, y+64, color)
            if length:
                fig.text(x+length/2, y+44, round(plan[key]/60), 19,
                         INK if color == AMBER else "white", True, "m")
            x += length
    fig.text(36, 373, "막대 안은 분 단위 반올림 값, 오른쪽은 전체 여정시간(시:분:초)", 17, MUTED)
    fig.text(1044, 373, hms(row["gapSeconds"])+" 단축", 22, GREEN, True, "r")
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
    fig = Figure(439, "증분 충전 A*가 줄인 작업", f"복수 충전 {len(cases)}건   /   1%p 간격   /   충전소 도착 여유 5%   /   고잔량 감속")
    fig.legend(757, 43, "표준 A*", BLUE)
    fig.legend(889, 43, "증분 충전 A*", GREEN)
    for i, (title, values) in enumerate([("탐색시간 중앙값", times), ("생성 후보 합계", generated),
                                         ("확장 상태 합계", expanded)]):
        y = 159 + i*95
        fig.text(36, y+15, title, 19, bold=True)
        for j, v in enumerate(values):
            bar_y = y + j*31
            fig.box(239, bar_y-10, 239+620*v/max(values), bar_y+10, (BLUE, GREEN)[j])
            fig.text(1044, bar_y, f"{v:.2f} ms" if i == 0 else f"{v:,}개", 20,
                     (BLUE, GREEN)[j], True, "r")
    fig.text(36, 412, "각 지표는 0부터 시작하며, 같은 지표 안에서 두 막대의 길이를 비교합니다.", 17, MUTED)
    fig.save("ev-search-cost")


def grid():
    rows = load("landmark-tenth-grid-comparison")["cases"]
    fig = Figure(380, "잔량 계산 간격을 좁히면", f"증분 충전 A*   /   같은 {len(rows)}개 조건   /   1%p 간격을 여정시간 기준으로 사용")
    fig.text(36, 151, "계산 간격", 19, bold=True)
    fig.text(195, 151, "평균 여정시간 단축 (초)", 19, GREEN, True)
    fig.text(652, 151, "탐색시간 중앙값 (ms)", 19, BLUE, True)
    fig.box(615, 138, 616, 345, RULE)
    for i, step in enumerate(("1", "0.5", "0.1")):
        y = 204 + i*62
        savings = float(mean(Fraction(r["grids"]["1"]["time"]) -
                             Fraction(r["grids"][step]["time"]) for r in rows))
        ms = median(median(r["grids"][step]["wallMs"]) for r in rows)
        fig.text(36, y, step+"%p", 21, bold=True)
        for x, val, limit, color in ((195, savings, 50, GREEN), (652, ms, 70, BLUE)):
            fig.box(x, y-12, x+298*val/limit, y+12, color)
            fig.text(x+377, y, f"{val:.2f}", 20, color, True, "r")
    fig.save("ev-grid")


def queues():
    data = load("queue-policy-finish")
    fig = Figure(499, "주행 중 재탐색으로 아낀 시간", "최초 계획 유지 시간에서 재탐색 시간을 뺀 값   /   분:초   /   시드 01~10")
    fig.legend(748, 43, "단축 (+)", GREEN)
    fig.legend(890, 43, "지연 (-)", "#AB4026")
    start, step = 293, 75.5
    for i in range(10):
        fig.text(start + i*step + 35, 143, f"{i+1:02}", 17, MUTED, True, "m")
    fig.text(36, 143, "대기 모형", 17, MUTED, True)
    fig.text(144, 143, "여정", 17, MUTED, True)
    labels = {"seoul-gocheok": "서울 → 고척", "busan-haeundae": "부산 → 해운대", "daejeon-airport": "대전 → 청주공항"}
    for j, model in enumerate(("independent", "persistent")):
        for i, journey in enumerate(data["journeys"]):
            y = 187 + j*151 + i*45
            if not i:
                fig.text(36, y+45, ("독립 추첨", "누적")[j], 18, bold=True)
            fig.text(144, y, labels[journey["id"]], 16, bold=True)
            values = {r["seed"]: round(r["savedSeconds"]) for r in journey["runs"] if r["model"] == model}
            for k in range(10):
                v, x = values[k+1], start + k*step
                m, s = divmod(abs(v), 60)
                bg, color = ("#EDF1F4", MUTED)
                if v:
                    bg, color = (GREEN, "white") if v > 0 else ("#AB4026", "white")
                fig.box(x, y-20, x+71, y+20, bg)
                label = ("+" if v>0 else "-")+f"{m}:{s:02}" if v else "0"
                fig.text(x+35, y, label, 16, color, True, "m")
    fig.box(36, 307, 1044, 308, RULE)
    fig.text(36, 471, "0은 초 단위로 반올림했을 때 같은 시각에 도착한 경우입니다.", 17, MUTED)
    fig.save("ev-queues")


if __name__ == "__main__":
    nearest()
    search_cost()
    grid()
    queues()

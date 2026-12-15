"""Run the local EV route comparison map with Python's standard library."""

from __future__ import annotations

import argparse
import csv
import json
import math
import mimetypes
import re
import threading
import traceback
import unicodedata
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from route_engine import EVRouter, QUEUE_UPDATE_INTERVAL_SECONDS, SEEDS, VEHICLE_PROFILES
from queue_workload import QUEUE_MODELS, queue_wait
from queue_backup import backup_result
from search_demo import search_demo
from landmark_web import landmark_research
from tradeoff_web import TradeoffResults


PROJECT = Path(__file__).resolve().parent
DATA = PROJECT.parents[1] / "data" / "ev" / "processed"
WEB = PROJECT / "web"
MAX_BODY_BYTES = 8192
MAX_SIMULATED_WAIT_SECONDS = 180 * 60
MAX_QUEUE_EPOCH = 1008
QUEUE_EPOCH_ERROR = f"대기시간 갱신 단계는 0부터 {MAX_QUEUE_EPOCH}까지의 정수여야 합니다."

DEMO = {
    "origin": {"label": "서울역", "lat": 37.554722, "lon": 126.970833},
    "destination": {"label": "고척스카이돔", "lat": 37.4985266, "lon": 126.8662741},
    "vehicleProfile": "ray-ev",
    "batteryKwh": VEHICLE_PROFILES["ray-ev"].battery_kwh,
    "socPercent": 9,
    "seed": 2,
}

# Local reference points for common searches. Charger names and addresses are
# also indexed from the selected road graph's matching output.
PLACES = (
    ("서울시청", 37.566295, 126.977945, "서울|Seoul"),
    ("서울역", 37.554722, 126.970833, "Seoul Station"),
    ("수원시청", 37.263573, 127.028627, "수원|Suwon"),
    ("수원역", 37.265847, 126.999721, "Suwon Station"),
    ("인천시청", 37.456269, 126.705174, "인천|Incheon"),
    ("춘천시청", 37.881310, 127.729970, "춘천|Chuncheon"),
    ("강릉시청", 37.752081, 128.875899, "강릉|Gangneung"),
    ("청주시청", 36.64241, 127.489, "청주|Cheongju"),
    ("천안시청", 36.815124, 127.113893, "천안|Cheonan"),
    ("세종시청", 36.480050, 127.289080, "세종|Sejong"),
    ("대전시청", 36.35044, 127.38455, "대전|Daejeon"),
    ("대전역", 36.332514, 127.434086, "Daejeon Station"),
    ("대구시청", 35.871435, 128.601435, "대구|Daegu"),
    ("울산시청", 35.538997, 129.311367, "울산|Ulsan"),
    ("부산시청", 35.179820, 129.075087, "부산|Busan"),
    ("부산역", 35.115240, 129.041420, "Busan Station"),
    ("창원시청", 35.228020, 128.681108, "창원|Changwon"),
    ("전주시청", 35.824194, 127.147953, "전주|Jeonju"),
    ("광주시청", 35.159545, 126.852601, "광주|Gwangju"),
    ("목포시청", 34.811835, 126.392238, "목포|Mokpo"),
    ("제주시청", 33.499592, 126.531183, "제주|Jeju"),
    ("서귀포시청", 33.254110, 126.560083, "서귀포|Seogwipo"),
)

COORDINATES = re.compile(r"\s*([+-]?\d+(?:\.\d+)?)\s*[, ]\s*([+-]?\d+(?:\.\d+)?)\s*")


def normalize(text: str) -> str:
    return "".join(character for character in unicodedata.normalize("NFKC", text).casefold() if character.isalnum())


def in_korea(lat: float, lon: float) -> bool:
    return 32.9 <= lat <= 39.8 and 124.0 <= lon <= 132.5


def search_index(stations: list[dict], osm_places: Path | None) -> list[tuple[dict, str, set[str], str]]:
    rows = []
    by_name = defaultdict(list)

    def add(label: str, lat: float, lon: float, detail: str, aliases: str = "", address: str = "") -> None:
        label_key = normalize(label)
        if not label_key or not in_korea(lat, lon):
            return
        alias_keys = {normalize(alias) for alias in aliases.split("|")} - {"", label_key}
        for index in by_name[label_key]:
            previous, _, previous_aliases, previous_address = rows[index]
            if abs(lat - previous["lat"]) <= 0.0014 and abs(lon - previous["lon"]) <= 0.0017:
                previous_aliases.update(alias_keys)
                if address and not previous_address:
                    rows[index] = previous, label_key, previous_aliases, normalize(address)
                return
        by_name[label_key].append(len(rows))
        rows.append(({"label": label, "lat": lat, "lon": lon, "detail": detail}, label_key, alias_keys, normalize(address)))

    for label, lat, lon, aliases in PLACES:
        add(label, lat, lon, "지역 기준점", aliases)
    for station in stations:
        address = station.get("address") or ""
        add(station["name"], station["lat"], station["lon"], address or "한전 충전소", address=address)
    if osm_places is not None and osm_places.is_file():
        with osm_places.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                add(row["label"], float(row["lat"]), float(row["lon"]), row["detail"], row["aliases"])
    return rows


def find_places(query: str, rows: list[tuple[dict, str, set[str], str]]) -> list[dict]:
    if match := COORDINATES.fullmatch(query):
        lat, lon = map(float, match.groups())
        if in_korea(lat, lon):
            return [{"label": f"{lat:.5f}, {lon:.5f}", "lat": lat, "lon": lon, "detail": "입력 좌표"}]
        return []

    query = normalize(query)
    if not query:
        return []
    matches: list[list[dict]] = [[], [], [], [], []]
    for place, label, aliases, address in rows:
        if query == label:
            score = 0
        elif query in aliases:
            score = 1
        elif label.startswith(query) or any(alias.startswith(query) for alias in aliases):
            score = 2
        elif query in label or any(query in alias for alias in aliases):
            score = 3
        elif query in address:
            score = 4
        else:
            continue
        if len(matches[score]) < 8:
            matches[score].append(place)
    results = [place for group in matches for place in group][:8]
    same_name = Counter(place["label"] for place in results)
    return [
        dict(place, detail=f'{place["detail"]} · {place["lat"]:.3f}, {place["lon"]:.3f}')
        if same_name[place["label"]] > 1 else place
        for place in results
    ]


def number(value, minimum: float, maximum: float, message: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise ValueError(message)
    if not minimum <= value <= maximum or not math.isfinite(value):
        raise ValueError(message)
    return float(value)


def route_point(value, name: str) -> dict:
    message = f"{name}를 검색 결과나 지도에서 선택해 주세요."
    if not isinstance(value, dict):
        raise ValueError(message)
    lat = number(value.get("lat"), 32.9, 39.8, message)
    lon = number(value.get("lon"), 124.0, 132.5, message)
    label = value.get("label")
    return {"lat": lat, "lon": lon, "label": label.strip()[:120] if isinstance(label, str) else ""}


def route_seed(value) -> int:
    if type(value) is not int or value not in SEEDS:
        raise ValueError("대기시간 시드는 1부터 10까지 선택해 주세요.")
    return value


def route_queue_epoch(value) -> int:
    if type(value) is not int or not 0 <= value <= MAX_QUEUE_EPOCH:
        raise ValueError(QUEUE_EPOCH_ERROR)
    return value


def route_queue_model(value) -> str:
    if value not in QUEUE_MODELS:
        raise ValueError("대기시간 모형은 독립 추첨 또는 누적 대기열이어야 합니다.")
    return value


def route_wait_overrides(value, station_ids: set[str]) -> dict[str, int] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("변경할 충전소와 대기시간을 확인해 주세요.")
    for station_id, seconds in value.items():
        if station_id not in station_ids or type(seconds) is not int or not 0 <= seconds <= MAX_SIMULATED_WAIT_SECONDS:
            raise ValueError("등록된 충전소의 대기시간을 0~180분 사이로 입력해 주세요.")
    return value


class EVServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], router: EVRouter, osm_places: Path | None = None):
        self.router = router
        self.route_lock = threading.Lock()
        self.stations = router.stations
        self.station_ids = {station["id"] for station in self.stations}
        self.places = search_index(self.stations, osm_places)
        try:
            self.tradeoffs = TradeoffResults(PROJECT / "experiments", self.stations)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.tradeoffs = None
            print(f"시간·충전비 실험 결과를 불러올 수 없습니다. {error}", flush=True)
        super().__init__(address, EVHandler)


class EVHandler(BaseHTTPRequestHandler):
    full_map_available = True

    def reply(self, status: int, body: bytes, content_type: str, *, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        self.reply(status, data.encode("utf-8"), "application/json; charset=utf-8")

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        request = urlsplit(self.path)
        params = parse_qs(request.query, keep_blank_values=request.path in {
            "/api/waits", "/api/queue/backup", "/api/queue/escape"})
        if request.path == "/api/bootstrap":
            profiles = {
                key: {
                    "name": vehicle.name,
                    "batteryKwh": vehicle.battery_kwh,
                    "efficiencyKmPerKwh": 1 / (1_000 * vehicle.energy_per_m),
                    "chargingPowerKw": vehicle.power_limit_kw,
                }
                for key, vehicle in VEHICLE_PROFILES.items()
            }
            self.json(200, {"seeds": SEEDS, "stations": self.server.stations, "demo": DEMO, "vehicleProfiles": profiles,
                            "queueUpdateIntervalSeconds": QUEUE_UPDATE_INTERVAL_SECONDS})
        elif request.path == "/api/places":
            query = params.get("q", [""])[0][:150]
            self.json(200, {"places": find_places(query, self.server.places)})
        elif request.path == "/api/waits":
            try:
                seed = route_seed(int(params.get("seed", [""])[0]))
            except ValueError:
                self.json(400, {"error": "대기시간 시드는 1부터 10까지 선택해 주세요."})
                return
            try:
                epoch_param = params.get("queueEpoch", ["0"])[0]
                if not epoch_param.isdecimal():
                    raise ValueError(QUEUE_EPOCH_ERROR)
                queue_epoch = route_queue_epoch(int(epoch_param))
                model = route_queue_model(params.get("queueModel", ["independent"])[0])
            except ValueError as error:
                self.json(400, {"error": str(error)})
                return
            waits = {station["id"]: queue_wait(seed, station["id"], queue_epoch, model)
                     for station in self.server.stations}
            self.json(200, {"waits": waits, "queueEpoch": queue_epoch, "queueModel": model})
        elif request.path in {"/api/tradeoffs", "/api/tradeoffs/scenarios"}:
            self.send_tradeoffs(request.path, params)
        elif request.path == "/api/queue/backup":
            try:
                with self.server.route_lock:
                    result = backup_result(self.server.router, params)
            except ValueError as error:
                self.json(400, {"error": str(error)})
            except Exception:
                traceback.print_exc()
                self.json(503, {"error": "예비 충전소의 주행 경로를 확인하지 못했습니다."})
            else:
                self.json(200, result)
        elif request.path == "/api/search-demo":
            self.json(200, search_demo())
        elif request.path == "/api/queue/escape":
            try:
                self.send_arrival_escape(params)
            except ValueError as error:
                self.json(400, {"error": str(error)})
            except Exception:
                traceback.print_exc()
                self.json(503, {"error": "대기 중인 충전소에서 예비 충전소를 거치는 경로를 확인하지 못했습니다."})
        elif request.path in {"/api/queue/study", "/api/queue/arrival-shock"}:
            filename = "queue-arrival-shock.json" if request.path.endswith("/arrival-shock") else "queue-policy-finish.json"
            try:
                data = (PROJECT / "experiments" / filename).read_bytes()
            except FileNotFoundError:
                self.json(503, {"error": "완주 대기 실험 결과 파일이 없습니다."})
                return
            self.reply(200, data, "application/json; charset=utf-8")
        elif request.path == "/api/research/landmarks":
            try:
                result = landmark_research(PROJECT / "experiments/multistop-landmark-networks.json", params)
            except FileNotFoundError:
                self.json(503, {"error": "랜드마크 후보 도로망 파일을 불러올 수 없습니다."})
            except ValueError as error:
                self.json(400, {"error": str(error)})
            else:
                if not params:
                    result = {**result, "fullMapAvailable": self.full_map_available}
                self.json(200, result)
        elif request.path.startswith("/api/"):
            self.json(404, {"error": "요청한 기능을 찾을 수 없습니다."})
        else:
            self.send_static(request.path)

    def send_arrival_escape(self, params):
        from queue_escape import arrival_escape

        def one(k, default=None):
            vals = params.get(k, [default])
            if len(vals) != 1 or vals[0] in (None, ""):
                raise ValueError(f"{k} 값 하나가 필요합니다.")
            return vals[0]

        sid, backup = one("stationId"), one("backupStationId")
        if sid == backup or not {sid, backup}.issubset(self.server.station_ids):
            raise ValueError("서로 다른 등록 충전소 두 곳이 필요합니다.")
        vehicle = VEHICLE_PROFILES.get(one("vehicleProfile", "ray-ev"))
        if vehicle is None:
            raise ValueError("지원하지 않는 차량입니다.")
        capacity = vehicle.battery_kwh or number(float(one("batteryKwh")), 1, 300, "배터리 용량을 확인해 주세요.")
        soc = number(float(one("socPercent")), 0, 100, "현재 잔량을 확인해 주세요.")
        reserve = number(float(one("reservePercent", 5)), 0, 100, "최소 도착 잔량을 확인해 주세요.")
        dest = route_point({"lat": float(one("destLat")), "lon": float(one("destLon"))}, "목적지")
        side = int(one("entrySide")) if "entrySide" in params else None
        with self.server.route_lock:
            result = arrival_escape(self.server.router, sid, side, backup, soc, reserve, vehicle,
                                    capacity, (dest["lat"], dest["lon"]))
        self.json(200, result)

    def send_tradeoffs(self, path: str, params: dict[str, list[str]]) -> None:
        results = self.server.tradeoffs
        if results is None:
            self.json(503, {"error": "시간·충전비 실험 결과를 불러올 수 없습니다."})
        elif path == "/api/tradeoffs":
            self.json(200, results.catalog())
        else:
            try:
                journey = params["journey"][0]
                soc = int(params["soc"][0])
            except (KeyError, ValueError):
                self.json(400, {"error": "실험 여정과 배터리 잔량을 선택해 주세요."})
                return
            try:
                result = results.scenarios(journey, soc)
            except KeyError:
                self.json(404, {"error": "선택한 여정과 배터리 잔량의 실험 결과가 없습니다."})
                return
            self.json(200, result)

    def send_static(self, path: str) -> None:
        web = WEB.resolve()
        try:
            target = (web / (unquote(path).lstrip("/") or "index.html")).resolve()
            if not target.is_relative_to(web) or not target.is_file():
                raise FileNotFoundError(path)
            content = target.read_bytes()
        except (OSError, ValueError):
            self.send_error(404)
            return
        content_type = mimetypes.guess_type(target)[0] or "application/octet-stream"
        if target.suffix in {".html", ".css", ".js", ".svg"}:
            content_type += "; charset=utf-8"
        self.reply(200, content, content_type, cache="no-cache")

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        batch = path == "/api/route/batch"
        if path not in {"/api/route", "/api/route/batch", "/api/queue/options"}:
            self.json(404, {"error": "요청한 기능을 찾을 수 없습니다."})
            return
        if self.headers.get_content_type() != "application/json":
            self.json(415, {"error": "경로 요청을 JSON 형식으로 보내 주세요."})
            return

        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY_BYTES:
                raise ValueError("경로 요청 내용의 크기를 확인해 주세요.")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("경로 요청의 형식을 확인해 주세요.")
            origin = route_point(payload.get("origin"), "출발지")
            destination = route_point(payload.get("destination"), "도착지")
            profile_key = payload.get("vehicleProfile", "custom")
            if not isinstance(profile_key, str) or profile_key not in VEHICLE_PROFILES:
                raise ValueError("지원하는 차량 설정을 선택해 주세요.")
            vehicle = VEHICLE_PROFILES[profile_key]
            capacity = vehicle.battery_kwh
            if capacity is None:
                capacity = number(payload.get("batteryKwh"), 1, 300, "배터리 용량을 1~300 kWh 사이로 입력해 주세요.")
            charge = number(payload.get("socPercent"), 0, 100, "현재 잔량을 0~100% 사이로 입력해 주세요.")
            seed = None if batch or path == "/api/queue/options" else route_seed(payload.get("seed"))
            queue_epoch = 0 if batch else route_queue_epoch(payload.get("queueEpoch", 0))
            overrides = None if batch else route_wait_overrides(payload.get("waitOverrides"), self.server.station_ids)
            queue_model = route_queue_model(payload.get("queueModel", "independent"))
            if path == "/api/route" and queue_model == "persistent":
                modeled = {sid: queue_wait(seed, sid, queue_epoch, queue_model) for sid in self.server.station_ids}
                overrides = modeled | (overrides or {})
            heading = payload.get("heading")
            toward = None
            if not batch and heading is not None:
                point = route_point(heading, "주행 방향")
                toward = point["lat"], point["lon"]
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            self.json(400, {"error": "경로 요청의 형식을 확인해 주세요."})
            return
        except ValueError as error:
            self.json(400, {"error": str(error)})
            return

        try:
            with self.server.route_lock:
                if path == "/api/queue/options":
                    router = self.server.router
                    source, target, battery, initial = router._trip_inputs(origin, destination, capacity, charge, vehicle)
                    plan = router._drive(source, target, battery, initial, vehicle=vehicle, toward=toward)
                    result = {"options": [router._result("time", candidate, battery, initial, None, vehicle)
                                          for candidate in plan.options],
                              "searchLimited": plan.truncated}
                elif batch:
                    result = self.server.router.route_batch(origin, destination, capacity, charge, vehicle=vehicle)
                else:
                    result = self.server.router.route(origin, destination, capacity, charge, seed, vehicle=vehicle,
                                                     wait_overrides=overrides, toward=toward, queue_epoch=queue_epoch)
                    result["queueModel"] = queue_model
            self.json(200, result)
        except ValueError as error:
            self.json(422, {"error": str(error)})
        except Exception:
            traceback.print_exc()
            self.json(500, {"error": "경로 계산 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."})


class LandmarkHandler(EVHandler):
    """Serve only the experiment UI and its solver from the tracked candidate network."""

    full_map_available = False

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path in {"/", "/landmarks.html"}:
            self.send_static("/landmarks.html")
        elif path in {"/styles.css", "/landmarks.css", "/landmarks.js", "/api/research/landmarks"}:
            super().do_GET()
        else:
            self.unavailable()

    def do_POST(self) -> None:
        self.unavailable()

    def unavailable(self) -> None:
        self.json(404, {"error": "랜드마크 전용 모드입니다. 전국 지도 기능은 전체 데이터로 서버를 실행해야 사용할 수 있습니다."})


def open_server(address, data_dir: Path, *, landmarks_only: bool = False):
    if landmarks_only:
        return ThreadingHTTPServer(address, LandmarkHandler)
    return EVServer(address, EVRouter(data_dir), data_dir / "osm-places.csv")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--data-dir", default=DATA, type=Path)
    parser.add_argument("--landmarks-only", action="store_true",
                        help="Run the four-algorithm landmark experiment without the nationwide data directory.")
    args = parser.parse_args()
    try:
        data_dir = args.data_dir.resolve()
        with open_server((args.host, args.port), data_dir, landmarks_only=args.landmarks_only) as server:
            title = "EV landmark experiment" if args.landmarks_only else "EV route comparison"
            print(f"{title} at http://{args.host}:{server.server_address[1]}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except FileNotFoundError as error:
        parser.exit(1, f"서버를 시작할 수 없습니다. {error}\n"
                       "전국 지도 데이터 없이 랜드마크 실험을 열려면 --landmarks-only 옵션을 사용하세요.\n")
    except OSError as error:
        parser.exit(1, f"서버를 시작할 수 없습니다. {error}\n")


if __name__ == "__main__":
    main()

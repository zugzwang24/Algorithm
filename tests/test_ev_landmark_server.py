"""A clean checkout must serve the working four-algorithm experiment without data/ev."""

import json
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sites" / "ev-routing"))
from serve import open_server


@contextmanager
def landmark_server():
    with TemporaryDirectory() as temp, open_server(("127.0.0.1", 0), Path(temp), landmarks_only=True) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


class LandmarkServerTests(unittest.TestCase):
    def test_serves_ui_and_calculates_all_four_plans_without_nationwide_files(self):
        with landmark_server() as url:
            for path in ("/", "/landmarks.html", "/styles.css", "/landmarks.css", "/landmarks.js"):
                with urlopen(url + path, timeout=5) as page:
                    self.assertEqual(page.status, 200)
                    if path == "/":
                        self.assertIn("네 알고리즘 비교", page.read().decode())
            api = url + "/api/research/landmarks"
            with urlopen(api, timeout=5) as response:
                catalog = json.load(response)
            self.assertFalse(catalog["fullMapAvailable"])
            journey = "southwest/southwest-jeonju-mokpo"
            self.assertIn(journey, [entry["id"] for entry in catalog["journeys"]])
            with urlopen(api + f"?journey={journey}&soc=25&reserve=5&curve=taper-sensitivity&step=1&seed=4",
                         timeout=15) as response:
                results = {entry["method"]: entry["plan"] for entry in json.load(response)["results"]}
            self.assertEqual(set(results), {"astar", "incremental-astar", "dijkstra", "greedy"})
            self.assertTrue(all(plan and plan["stops"] for plan in results.values()))
            self.assertEqual(results["astar"]["totalSeconds"], results["incremental-astar"]["totalSeconds"])
            self.assertLess(results["dijkstra"]["totalSeconds"], results["greedy"]["totalSeconds"])

    def test_full_map_actions_are_unavailable(self):
        with landmark_server() as url:
            for request in (url + "/index.html", url + "/api/bootstrap", Request(url + "/api/route", data=b"{}")):
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=5)
                with error.exception as response:
                    self.assertEqual(response.code, 404)
                    self.assertIn("랜드마크 전용 모드", json.load(response)["error"])


if __name__ == "__main__":
    unittest.main()

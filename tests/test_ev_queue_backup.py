"""Physical ingress/egress and battery accounting for the one-stop backup check."""

from dataclasses import replace
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from threading import Lock, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sites/ev-routing"))
import queue_backup as qb
from route_engine import Anchor, RoadGraph
from serve import EVHandler


class BackupTests(unittest.TestCase):
    def setUp(self):
        def anchor(seg, u, v, lon):
            return Anchor(seg, seg, u, v, .5, 100, 12, 12, (37, lon),
                          (37, lon-.0004), (37, lon+.0004), True, True, True, True)
        self.a = anchor(10, 1, 2, 127)
        self.b = anchor(11, 2, 3, 127.001)
        def row(id, a, gap):
            return dict(id=id, station_name=id, usage="공용", snap_latitude=str(a.point[0]),
                        snap_longitude=str(a.point[1]), distance_m=str(gap), allow_turnaround="0",
                        u=str(a.u), v=str(a.v), enter_from_u="1", enter_from_v="1")
        self.rows = {"a": row("a", self.a, 5), "b": row("b", self.b, 15)}
        self.router = SimpleNamespace(_anchors=self.rows)
        self.graph = RoadGraph.__new__(RoadGraph)
        self.graph.station_anchor = lambda row: self.a if row["id"] == "a" else self.b
        self.graph.local_time_factor = 1
        self.graph.adjacent = lambda node: ()
        self.graph.turns = {}

    def witness(self, side):
        return qb._witness(self.router, self.graph, "a", side)[0]

    def test_directed_route_not_euclidean_or_arbitrary_uturn(self):
        witness = self.witness(1)
        self.assertEqual((witness["backupStationId"], witness["roadDistanceM"], witness["modelDistanceM"]),
                         ("b", 100, 120))
        self.assertIsNone(self.witness(2))  # entered from B's side and cannot reverse on this access road
        self.graph.turns = {2: [("no_left_turn", 10, 11)]}
        self.assertIsNone(self.witness(1))
        self.graph.turns = {}
        self.b = replace(self.b, enter_u=False)
        self.assertIsNone(self.witness(1))

    def test_require_distinct_public_station_and_unambiguous_access(self):
        self.rows["b"]["usage"] = "비공용"
        self.assertIsNone(self.witness(1))
        self.rows["b"].update(usage="공용", snap_longitude=self.rows["a"]["snap_longitude"])
        self.assertIsNone(self.witness(1))
        params = {"stationId": ["a"], "socPercent": ["80"]}
        with patch.object(qb, "_cached_witness", side_effect=AssertionError("must not guess a heading")):
            self.assertEqual(qb.backup_result(self.router, params)["reason"], "entry-direction-unconfirmed")
            self.assertEqual(qb.backup_result(self.router, {**params, "entrySide":["3"]})["status"], "unconfirmed")
        self.rows["a"]["allow_turnaround"] = "1"
        self.assertEqual(qb._anchored_side(self.rows["a"], None), (True, None))

    def test_validate_budget_with_extra_access_distance_and_reserve(self):
        witness = self.witness(1)
        base = {"stationId":["a"], "entrySide":["1"], "reservePercent":["5"]}
        with patch.object(qb, "_cached_witness", return_value=(witness, False)):
            enough = qb.backup_result(self.router, {**base, "socPercent":["5.0669"]})
            low = qb.backup_result(self.router, {**base, "socPercent":["5.0668"]})
            self.assertEqual(enough["status"], "reachable")
            self.assertEqual(enough["requiredSocPercent"], 5.0669)
            self.assertEqual((low["status"], low["backupStationId"]), ("unconfirmed", None))
            self.assertEqual(qb.backup_result(self.router, {**base, "socPercent":["5"]})["reason"],
                             "no-energy-above-reserve")
            self.assertRaises(ValueError, qb.backup_result, self.router, {**base, "socPercent":["nan"]})

    def test_http_contract_and_malformed_soc(self):
        # No SQLite file is needed to test transport and exact query arguments.
        class QuietHandler(EVHandler):
            def log_message(self, *_):
                pass
        with ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler) as server:
            server.route_lock = Lock()
            server.router = self.router
            server.station_ids = set(self.rows)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}/api/queue/"
            params = "?stationId=a&entrySide=1&socPercent=9.5&reservePercent=5&vehicleProfile=ray-ev"
            try:
                with patch.object(qb, "_cached_witness", return_value=(self.witness(1), False)):
                    with urlopen(url+"backup"+params, timeout=3) as resp:
                        self.assertEqual(json.load(resp)["backupStationId"], "b")
                    with self.assertRaises(HTTPError) as error:
                        urlopen(url+"backup"+params+"&socPercent=13", timeout=3)
                    self.assertEqual(error.exception.code, 400)
                    error.exception.close()
                with patch("queue_escape.arrival_escape", return_value={"status":"unconfirmed"}) as escape:
                    with urlopen(url+"escape"+params+"&backupStationId=b&destLat=37&destLon=127", timeout=3) as resp:
                        self.assertEqual(json.load(resp)["status"], "unconfirmed")
                    args = escape.call_args.args
                    self.assertEqual(args[1:6], ("a", 1, "b", 9.5, 5))
                    self.assertEqual(args[-2:], (35.2, (37, 127)))
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()

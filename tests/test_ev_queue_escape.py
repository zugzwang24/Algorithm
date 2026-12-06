"""A trip may leave the primary station only if both legs and the charge at the backup fit."""
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sites/ev-routing"))
from queue_escape import arrival_escape
from route_engine import Anchor, DrivingLeg, EVRouter, VEHICLE_PROFILES


def make_anchor(seg, u, v, lon):
    return Anchor(seg, seg, u, v, .5, 100, 12, 12, (37, lon), (37, lon-.001), (37, lon+.001),
                  True, True, True, True)


class EscapeTests(TestCase):
    def setUp(self):
        self.a, self.b = make_anchor(1, 11, 12, 127), make_anchor(2, 21, 22, 127.01)
        self.end = make_anchor(3, 31, 32, 127.15)
        def row(anchor, name):
            return {"u":str(anchor.u), "v":str(anchor.v), "enter_from_u":"1", "enter_from_v":"1",
                    "allow_turnaround":"0", "snap_latitude":"37", "snap_longitude":str(anchor.point[1]),
                    "usage":"공용", "distance_m":"10", "station_name":name}
        self.router = EVRouter.__new__(EVRouter)
        self.router._anchors = {"A":row(self.a,"A"),"B":row(self.b,"B")}
        self.router.stations = [{"id":"B","name":"B","lat":37,"lon":127.01,"powerKw":50}]
        self.router.graph_path = Path(__file__)
        self.graph = Mock(truncated=False)
        self.graph.station_anchor.side_effect = [self.a,self.b]
        self.graph.snap.return_value = self.end
        self.allow_onward = True
        def search(a,b,budget,leave_side,enter_side=None,**kwargs):
            if a is self.end: raise AssertionError("Wrong direction")
            if b.segment == self.b.segment:
                if leave_side != 11 or enter_side != 21 or budget < 1000: return None
                return DrivingLeg(1000,100,(a.point,b.point),21)
            if not self.allow_onward or leave_side != 21 or budget < 15000: return None
            return DrivingLeg(15000,1500,(a.point,b.point),31)
        self.graph.search.side_effect = search
        self.addCleanup(arrival_escape.cache_clear)

    def run_escape(self, soc=7, side=11):
        with patch("queue_escape.sqlite3.connect"), patch("queue_escape.RoadGraph",return_value=self.graph):
            return arrival_escape(self.router,"A",side,"B",soc,5,VEHICLE_PROFILES["ray-ev"],35.2,self.end.point)

    def test_no_charge_at_primary_and_reserve_on_both_legs(self):
        result = self.run_escape()
        self.assertEqual(result["status"],"reachable")
        r=result["option"]
        self.assertEqual(r["stop"]["stationId"],"B")
        self.assertEqual(r["stop"]["entrySide"],21)
        self.assertGreaterEqual(r["stop"]["arrivalSocLowerBoundPercent"],5)
        self.assertEqual(r["arrivalSocPercent"],5)
        self.assertGreater(r["chargeSeconds"],0)
        self.assertEqual(r["distanceMeters"],16030)
        self.assertEqual(r["waitSeconds"],0)  # hand off the wait to the simulator clock

    def test_energy_budget_rejects_nominally_close_backup(self):
        self.assertEqual(self.run_escape(5.5)["status"],"unconfirmed")

    def test_backup_without_continuation_never_becomes_a_detour(self):
        self.allow_onward=False
        self.assertEqual(self.run_escape()["status"],"unconfirmed")

    def test_bad_primary_entry_cannot_invent_a_u_turn(self):
        self.assertEqual(self.run_escape(side=99)["reason"],"unknown-entry-side")

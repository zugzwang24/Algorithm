"""Battery-limited road search must preserve shorter alternatives at a common ingress."""

import math
import unittest

from route_engine import Anchor, Arc, RoadGraph


def make_anchor(segment, u, v, fraction):
    # Coincident test coordinates make the admissible straight-line bound zero.
    point = (36.0, 127.0)
    return Anchor(
        segment, segment, u, v, fraction, 1.0, 1.0, 1.0, point, point, point, True, False, False, True
    )


class RoadBatteryFrontierTest(unittest.TestCase):
    def setUp(self):
        self.start = make_anchor(90, 0, 1, 1.0)
        self.end = make_anchor(91, 6, 7, 0.0)
        self.roads = {
            1: [(2, 30, 1), (3, 20, 4)],
            2: [(4, 30, 1)],
            3: [(4, 25, 4)],
            4: [(5, 5, 1)],
            5: [(6, 20, 1)],
        }

    def test_matches_exhaustive_simple_paths_under_several_ranges(self):
        def walk(node, distance, duration):
            if node == 6:
                yield distance, duration
            for nxt, m, t in self.roads.get(node, ()):
                yield from walk(nxt, distance + m, duration + t)

        graph = RoadGraph.__new__(RoadGraph)
        graph.local_time_factor = 1
        graph.turns = {}

        def outgoing(node):
            return [
                Arc(nxt, node * 10 + nxt, node * 10 + nxt, m, t, self.start.point)
                for nxt, m, t in self.roads.get(node, ())
            ]

        graph.adjacent = outgoing

        for limit in (69, 70, 80, 84, 85, 100, math.inf):
            graph.remaining = 1000
            graph.truncated = False
            fastest = min(
                (item for item in walk(1, 0, 0) if item[0] <= limit), key=lambda item: item[1], default=None
            )
            result = graph.search(self.start, self.end, limit)
            self.assertEqual((result.metres, result.seconds) if result else None, fastest)
            self.assertFalse(graph.truncated)


if __name__ == "__main__":
    unittest.main()

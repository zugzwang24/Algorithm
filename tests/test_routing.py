"""Shortest-path correctness and incident isolation tests (no network requests)."""

import copy
import math
import unittest

import networkx as nx
from shapely.geometry import LineString

from routing import Router, incident_edges


def make_graph() -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph(crs="epsg:4326")
    for node, (lon, lat) in enumerate(
        [(127.28, 36.61), (127.281, 36.61), (127.282, 36.61),
         (127.281, 36.611), (127.29, 36.62)]
    ):
        graph.add_node(node, x=lon, y=lat)
    return graph


class RoutingTests(unittest.TestCase):
    def assert_matches_oracle(self, graph, source, target, blocked=frozenset()):
        oracle = graph.copy()
        oracle.remove_edges_from(blocked)
        try:
            expected = nx.shortest_path_length(oracle, source, target, weight="length")
        except nx.NetworkXNoPath:
            expected = None
        router = Router(graph)
        for name in ("dijkstra", "astar"):
            with self.subTest(algorithm=name, source=source, target=target):
                result = getattr(router, name)(source, target, blocked)
                self.assertEqual(result.found, expected is not None)
                self.assertGreaterEqual(result.elapsed_ms, 0)
                self.assertGreaterEqual(result.expanded_nodes, 0)
                self.assertGreaterEqual(result.relaxed_edges, 0)
                if expected is None:
                    self.assertIsNone(result.distance_m)
                    self.assertEqual(result.nodes, [])
                    self.assertEqual(result.edges, [])
                    continue
                self.assertAlmostEqual(result.distance_m, expected)
                self.assertEqual(result.nodes[0], source)
                self.assertEqual(result.nodes[-1], target)
                self.assertEqual(len(result.edges), len(result.nodes) - 1)
                total = 0
                for index, edge in enumerate(result.edges):
                    u, v, key = edge
                    self.assertEqual((u, v), tuple(result.nodes[index:index + 2]))
                    self.assertNotIn(edge, blocked)
                    total += graph[u][v][key]["length"]
                self.assertAlmostEqual(total, expected)

    def test_shortest_paths_and_rerouting_match_networkx(self):
        graph = make_graph()
        graph.add_edge(0, 1, key=7, length=100.0)
        graph.add_edge(0, 1, key=2, length=80.0)
        graph.add_edge(1, 2, key=0, length=100.0)
        graph.add_edge(0, 3, key=0, length=150.0)
        graph.add_edge(3, 2, key=0, length=140.0)
        graph.add_edge(2, 0, key=0, length=250.0)
        for blocked in (frozenset(), frozenset({(0, 1, 2)}), frozenset({(1, 2, 0)})):
            for source, target in ((0, 2), (2, 1), (3, 0), (0, 4)):
                self.assert_matches_oracle(graph, source, target, blocked)

    def test_parallel_edge_key_is_preserved(self):
        graph = make_graph()
        graph.add_edge(0, 1, key=5, length=20.0)
        graph.add_edge(0, 1, key=9, length=5.0)
        graph.add_edge(1, 2, key=3, length=5.0)
        router = Router(graph)
        for algorithm in (router.dijkstra, router.astar):
            self.assertEqual(algorithm(0, 2).edges, [(0, 1, 9), (1, 2, 3)])
            result = algorithm(0, 2, frozenset({(0, 1, 9)}))
            self.assertEqual(result.edges, [(0, 1, 5), (1, 2, 3)])
            self.assertEqual(result.distance_m, 25.0)

    def test_closure_can_make_route_unreachable(self):
        graph = make_graph()
        graph.add_edge(0, 1, key=0, length=10.0)
        graph.add_edge(1, 2, key=0, length=10.0)
        self.assert_matches_oracle(graph, 0, 2, frozenset({(1, 2, 0)}))

    def test_source_is_target_and_zero_cost_cycle(self):
        graph = make_graph()
        graph.add_edge(0, 1, key=0, length=0.0)
        graph.add_edge(1, 0, key=0, length=0.0)
        graph.add_edge(1, 2, key=0, length=1.0)
        self.assert_matches_oracle(graph, 0, 0)
        self.assert_matches_oracle(graph, 0, 2)
        self.assert_matches_oracle(graph, 4, 4)

    def test_astar_handles_lengths_smaller_than_geographic_distance(self):
        graph = nx.MultiDiGraph(crs="epsg:4326")
        graph.add_node(0, x=0.0, y=0.0)
        graph.add_node(1, x=10.0, y=0.0)
        graph.add_node(2, x=0.001, y=0.0)
        graph.add_edge(0, 2, key=0, length=10.0)
        graph.add_edge(0, 1, key=0, length=1.0)
        graph.add_edge(1, 2, key=0, length=1.0)
        # An unscaled geographic heuristic would terminate on the cost-10 edge.
        self.assert_matches_oracle(graph, 0, 2)
        self.assertEqual(Router(graph).astar(0, 2).distance_m, 2.0)

    def test_negative_and_nonfinite_lengths_are_rejected(self):
        for length in (-1.0, math.inf, -math.inf, math.nan):
            with self.subTest(length=length):
                graph = make_graph()
                graph.add_edge(0, 1, key=0, length=length)
                with self.assertRaises(ValueError):
                    Router(graph)

    def test_routing_does_not_modify_input_graph(self):
        graph = make_graph()
        graph.add_edge(0, 1, key=4, length=10.0, osmid=100)
        graph.add_edge(1, 0, key=8, length=10.0, osmid=100)
        original = copy.deepcopy(graph)
        blocked = incident_edges(graph, (0, 1, 4))
        router = Router(graph)
        router.dijkstra(0, 1, blocked)
        router.astar(0, 1, blocked)
        self.assertTrue(nx.utils.graphs_equal(graph, original))


class IncidentTests(unittest.TestCase):
    def test_reverse_key_and_osmid_order_can_differ(self):
        graph = make_graph()
        coordinates = [(127.28, 36.61), (127.2805, 36.6101), (127.281, 36.61)]
        graph.add_edge(0, 1, key=7, length=100.0, osmid=[10, 11],
                       geometry=LineString(coordinates))
        graph.add_edge(1, 0, key=3, length=100.0, osmid=[11, 10],
                       geometry=LineString(coordinates[::-1]))
        # Same OSM ID but a different physical path must remain available.
        graph.add_edge(1, 0, key=4, length=120.0, osmid=[10, 11],
                       geometry=LineString([coordinates[-1], (127.2805, 36.6102), coordinates[0]]))
        # Same shape but another OSM way must also remain available.
        graph.add_edge(1, 0, key=5, length=100.0, osmid=99,
                       geometry=LineString(coordinates[::-1]))
        self.assertEqual(incident_edges(graph, (0, 1, 7)), frozenset({(0, 1, 7), (1, 0, 3)}))

    def test_unsimplified_edges_use_endpoint_coordinates(self):
        graph = make_graph()
        graph.add_edge(0, 1, key=2, length=90.0, osmid=10)
        graph.add_edge(1, 0, key=8, length=90.0, osmid=10)
        graph.add_edge(1, 0, key=9, length=90.0, osmid=20)
        self.assertEqual(incident_edges(graph, (0, 1, 2)), frozenset({(0, 1, 2), (1, 0, 8)}))

    def test_directed_only_and_oneway_incidents(self):
        graph = make_graph()
        graph.add_edge(0, 1, key=0, length=10.0, osmid=1)
        self.assertEqual(incident_edges(graph, (0, 1, 0)), frozenset({(0, 1, 0)}))
        graph.add_edge(1, 0, key=9, length=10.0, osmid=1)
        self.assertEqual(incident_edges(graph, (0, 1, 0), bidirectional=False),
                         frozenset({(0, 1, 0)}))


if __name__ == "__main__":
    unittest.main()

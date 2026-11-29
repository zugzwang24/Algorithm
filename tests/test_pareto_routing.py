import unittest

import networkx as nx

from pareto_routing import ParetoRouter


class ParetoRoutingTests(unittest.TestCase):
    def test_includes_tradeoff_that_no_weighted_sum_prefers(self):
        graph = nx.MultiDiGraph()
        graph.add_edge(0, 1, length="3", highway="steps")
        graph.add_edge(1, 4, length="1")
        graph.add_edge(0, 2, length="2", highway="['steps']")
        graph.add_edge(2, 4, length="3")
        graph.add_edge(0, 4, key=11, length="6")
        graph.add_edge(0, 4, key=12, length="7")
        graph.add_edge(0, 4, key=13, length="6")

        routes = ParetoRouter(graph).search(0, 4).routes
        self.assertEqual([(r.distance_m, r.stairs_m) for r in routes], [(4, 3), (5, 2), (6, 0)])
        self.assertEqual(routes[1].nodes, [0, 2, 4])
        self.assertEqual(routes[1].edges, [(0, 2, 0), (2, 4, 0)])
        self.assertEqual(routes[2].edges, [(0, 4, 11)])

    def test_equal_distance_prefers_fewer_stairs_even_if_discovered_later(self):
        graph = nx.MultiDiGraph()
        graph.add_edge(0, 2, length=3, highway="steps")
        graph.add_edge(0, 1, length=3)
        graph.add_edge(1, 2, length=0)
        graph.add_edge(2, 1, length=0)

        routes = ParetoRouter(graph).search(0, 2).routes
        self.assertEqual([(r.distance_m, r.stairs_m, r.nodes) for r in routes], [(3, 0, [0, 1, 2])])

    def test_unreachable_and_same_endpoint(self):
        graph = nx.MultiDiGraph()
        graph.add_nodes_from([0, 1])
        router = ParetoRouter(graph)

        self.assertEqual(router.search(0, 1).routes, [])
        routes = router.search(0, 0).routes
        self.assertEqual([(r.distance_m, r.stairs_m, r.nodes, r.edges) for r in routes], [(0, 0, [0], [])])


if __name__ == "__main__":
    unittest.main()

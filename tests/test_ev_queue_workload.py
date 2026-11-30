import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sites" / "ev-routing"))
from queue_workload import queue_wait


class QueueWorkloadTest(unittest.TestCase):
    def test_seeded_national_museum_samples(self):
        expected = {"independent": [0, 26, 8, 0, 8, 0, 23], "persistent": [0, 0, 5, 3, 8, 6, 8]}
        for model, minutes in expected.items():
            self.assertEqual([queue_wait(4, "3084", e, model) for e in range(7)], [60 * n for n in minutes])

    def test_persistent_queue_is_independent_of_query_order_and_drains_at_most_two_minutes(self):
        by_epoch = {e: queue_wait(3, "3028", e, "persistent") for e in reversed(range(86))}
        for epoch in range(1, 86):
            queue = queue_wait(3, "3028", epoch, "persistent")
            self.assertEqual(by_epoch[epoch], queue)
            added = queue - max(0, by_epoch[epoch - 1] - 120)
            self.assertIn(added, (0, *range(180, 721, 60)))

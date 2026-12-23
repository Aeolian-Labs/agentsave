import unittest

from experiments.page_cost import measure


class PageCost(unittest.TestCase):
    def test_cold_count(self):
        sample = measure(16)
        self.assertEqual([sample[a]["opens"] for a in ("before", "after")], [34, 3])
        self.assertLess(sample["after"]["bytes"], sample["before"]["bytes"])
        self.assertGreater(sample["extra"]["payload"], 0)

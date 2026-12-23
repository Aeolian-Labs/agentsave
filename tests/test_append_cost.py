import unittest

from experiments.append_cost import compare
from experiments.lineage_cost import fixture


class AppendCost(unittest.TestCase):
    def test_grouping_and_index_are_distinct(self):
        result = compare(fixture(True)[:8], widths=(1, 4, 8), control=4)
        single, one, four, all_rows, full = result["arms"]
        self.assertEqual(single["append"]["opens"], 72)
        self.assertGreater(one["append"]["opens"], single["append"]["opens"])
        self.assertEqual(four["append"]["opens"], 38)
        self.assertEqual(all_rows["append"]["opens"], 19)
        self.assertEqual(four["append"]["heads"], 2)
        self.assertEqual(four["append"]["manifests"], 12)
        self.assertEqual(four["append"]["encodes"], 4)
        self.assertEqual(four["append"]["event_checks"], 40)
        self.assertLess(four["append"]["event_checks"], full["append"]["event_checks"])
        self.assertEqual(four["append"]["opens"], full["append"]["opens"])
        self.assertEqual(four["append"]["published"], full["append"]["published"])
        self.assertEqual(
            four["append"]["manifest_bytes"], full["append"]["manifest_bytes"]
        )
        self.assertEqual(four["before_calls"]["opens"], 12)
        self.assertEqual(len(result["path"]), 9)
        self.assertEqual(result["loose"]["files"], 18)
        self.assertEqual(result["cold"]["opens"], 18)
        self.assertEqual(result["warm"]["opens"], 0)

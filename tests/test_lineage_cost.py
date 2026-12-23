import unittest


class Cost(unittest.TestCase):
    def test_measure_real_paths(self):
        from experiments.lineage_cost import sample

        report = sample(False)
        self.assertEqual(report["packed"]["opens"], 9)
        self.assertEqual(report["build"]["opens"], 9)
        self.assertEqual(report["warm"]["opens"], 0)
        self.assertEqual(report["append"]["encodes"], 224)
        rows = report["queries"]
        self.assertEqual([r["row"] for r in rows], list(range(1, 113)))
        for row, opens, count in [(2, 3, 3), (56, 5, 3), (96, 9, 8), (6, 3, 1)]:
            self.assertEqual(rows[row - 1]["opens"], opens)
            self.assertEqual(rows[row - 1]["event_checks"], count)
            self.assertEqual(rows[row - 1]["encodes"], 0)

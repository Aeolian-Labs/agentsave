import unittest

from experiments import probes as p


class Probes(unittest.TestCase):
    def test_development(self):
        report = p.run(10, "single", 32)
        self.assertEqual(
            [report[k] for k in ["pairs", "familiar", "residual"]], [9216, 1462, 90]
        )
        self.assertEqual(report["greedy"], [[1, 2, 90]])
        self.assertEqual(report["remaining"], 0)

    def test_inseparable(self):
        # Distinct histories with all bits inverted have identical equality relations.
        self.assertEqual(p.adapt([("DDD", "LLL")], 3, 3), ([], 1))
        self.assertEqual(
            p.adapt([("DDL", "DLL"), ("DDL", "DDD")], 3, 1), ([[2, 3, 2]], 0)
        )

    def test_fixed_budget(self):
        pairs = [("DDD", "LDD"), ("DDD", "DLD"), ("DDD", "DDL")]
        self.assertEqual(p.adapt(pairs, 3, 1), ([[1, 2, 2]], 1))
        self.assertEqual(p.adapt(pairs, 3, 2), ([[1, 2, 2], [1, 3, 1]], 0))

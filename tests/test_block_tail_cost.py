import unittest

from experiments.block_tail_cost import compare, damage
from experiments.lineage_cost import fixture


class Work(unittest.TestCase):
    def test_boundary_and_active_payload(self):
        data = compare(fixture(True)[:8])
        arms = data["arms"]
        ref = arms["record"]
        self.assertEqual(ref["append"]["opens"], 72)
        self.assertEqual(len(data["path"]), 9)
        self.assertEqual(len(data["exports"]), 9)
        for name, width in [
            ("w1", 1),
            ("w4", 4),
            ("w8", 8),
            ("w16", 16),
            ("w16_level0", 16),
        ]:
            arm = arms[name]
            with self.subTest(name=name):
                a = arm["append"]
                self.assertEqual(
                    a["opens"], sum(2 + i // width + i % width for i in range(1, 9))
                )
                self.assertEqual(a["syncs"], 32)
                self.assertEqual(a["heads"], 8)
                self.assertEqual(a["encodes"], 16)
                self.assertEqual(a["compressions"], 8)
                self.assertEqual(a["event_checks"], ref["append"]["event_checks"])
                self.assertEqual(arm["retained"]["files"], 10)
                self.assertEqual(arm["inactive"]["files"], 9 // width * (width - 1))
                self.assertEqual(arm["cold"]["opens"], 1 + 9 // width + 9 % width)
                self.assertEqual(arm["warm"]["opens"], 0)
                self.assertEqual(arm["rebuild"], arm["build"])
                self.assertEqual(arm["active"]["payload"], arm["cold"]["bytes"])
        self.assertGreater(
            arms["w4"]["closure"]["compression_input"],
            arms["w4"]["last"]["compression_input"],
        )
        self.assertGreater(
            arms["w16_level0"]["append"]["bytes"], ref["append"]["bytes"]
        )
        self.assertEqual(
            arms["w16"]["append"]["inflated"], arms["w16_level0"]["append"]["inflated"]
        )

    def test_damage_matrix(self):
        d = damage(fixture(True)[:8], 4)
        self.assertEqual(d["inactive"], 6)
        self.assertEqual(len(d["active"]), 3)
        for case in d["active"]:
            self.assertEqual(case["rejected"], ["reason", "missing", "truncated"])
            self.assertTrue(case["restored"])
        self.assertEqual(d["after_inactive_loss"], "advanced")

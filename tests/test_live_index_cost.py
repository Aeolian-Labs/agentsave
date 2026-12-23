import unittest

from experiments.lineage_cost import fixture
from experiments.live_index_cost import compare, damage


class IndexStudy(unittest.TestCase):
    def test_charge_index_build_and_each_visible_update(self):
        result = compare(fixture(True)[:8])
        ordinary, strict, skip = result["arms"]
        self.assertEqual(ordinary["total"]["opens"], 72)
        self.assertEqual(len(result["path"]), 9)
        for arm in (strict, skip):
            self.assertEqual(arm["total"]["heads"], 8)
            self.assertEqual(arm["total"]["event_checks"], 8)
            self.assertEqual(arm["build"]["opens"], 4)
            self.assertEqual(arm["total"]["syncs"], 84)
            self.assertEqual(arm["total"]["manifests"], 9)
            self.assertEqual(arm["cache"]["files"], 18)
            self.assertEqual(arm["rebuilt"]["files"], 3)
            self.assertEqual(arm["rebuild"]["opens"], 21)
            self.assertEqual(
                arm["total"]["published"] - arm["cache"]["payload"],
                ordinary["total"]["published"],
            )
        self.assertEqual(strict["pin"], skip["pin"])
        self.assertEqual(strict["total"]["opens"] - skip["total"]["opens"], 64)
        self.assertEqual(result["after_each"].get("heads", 0), 0)
        self.assertEqual(result["after_each"]["opens"], 88)
        self.assertEqual(result["warm"]["opens"], 0)

    def test_blind_spot_is_visible(self):
        grid = damage()
        self.assertEqual(len(grid), 12)
        for row in grid:
            self.assertEqual(row["published"], row["mode"] == "skip")
            self.assertFalse(row["complete"])
            self.assertFalse(row["rebuilt"])
            self.assertTrue(row["restored_after_repair"])

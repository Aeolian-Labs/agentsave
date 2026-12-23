import unittest

from experiments import replay as r
from experiments import twins as t


class StudyTests(unittest.TestCase):
    def test_joint_and_consistency(self):
        rows: dict = {
            (i, a, s): [t.expected(i, a, s)] * (3 if s == "return" else 1)
            for i in range(8)
            for a in t.ARMS
            for s in r.STAGES
        }
        self.assertEqual(r.score(rows)["successful_pairs"], 8)
        key = (0, "east", "return")
        rows[key] = [("amber", "K")] * 3
        stats = r.score(rows)
        self.assertEqual(stats["successful_pairs"], 7)
        self.assertEqual(stats["consistent"], 16)
        self.assertEqual(stats["return"]["rule"], 48)
        self.assertEqual(stats["return"]["both"], 45)
        rows[key][1] = None
        self.assertEqual(r.score(rows)["consistent"], 15)
        self.assertEqual(r.score(rows)["gold_M"], 24)
        rows[key].pop()
        with self.assertRaises(ValueError):
            r.score(rows)

    def test_derive_answer_from_facts(self):
        facts = [
            [1, "red small", "PASS"],
            [2, "blue large", "FAIL"],
            [3, "red large", "FAIL"],
        ]
        data = {
            "trials": facts,
            "requested": "FAIL",
            "candidates": {"K": "red long", "M": "small gold"},
        }
        self.assertEqual(r.solve(data), ("small", "K"))
        data["final audit"] = [3, "PASS"]
        self.assertEqual(r.solve(data), ("red", "M"))

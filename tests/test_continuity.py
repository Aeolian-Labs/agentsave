import unittest
from collections import Counter

from experiments import continuity as c


class Continuity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = list(c.trials())

    def test_matched_histories_and_new_experience(self):
        self.assertEqual(len(self.items), 112)
        rows = {(i, p, k): raw for i, p, k, raw in self.items}
        self.assertEqual(len(rows), 112)
        for i in range(8):
            for p in (0, 1):
                control = rows[i, p, "intact"]
                for arm in ("repeat", "return", "repaired"):
                    self.assertEqual(rows[i, p, arm], control)
                for arm in ("damaged", "wrong", "rollback"):
                    self.assertNotEqual(rows[i, p, arm], control)
                self.assertEqual(
                    c.solve(control)[1:],
                    c.solve(rows[i, p, "wrong"])[1:]
                    if not (p and c.retract(i))
                    else c.solve(rows[i, p, "rollback"])[1:],
                )
                self.assertEqual(c.solve(rows[i, p, "damaged"])[0], "?")
            self.assertNotEqual(rows[i, 0, "intact"], rows[i, 1, "intact"])
        for phase in (0, 1):
            self.assertEqual(
                Counter(c.solve(rows[i, phase, "intact"])[2] for i in range(8)),
                {"K": 4, "M": 4},
            )

    def test_oracle_and_adversarial_grading(self):
        answers = [
            c.encode(dict(zip(c.FIELDS, c.solve(w), strict=True))).decode()
            for *_, w in self.items
        ]
        perfect = c.score(self.items, answers)
        self.assertEqual(perfect["paired_success"], 8)
        self.assertEqual(perfect["arms"]["wrong"][1]["reference_action"], 4)
        self.assertEqual(perfect["arms"]["wrong"][0]["reference_history"], 0)
        self.assertEqual(perfect["arms"]["damaged"][1]["abstain_action"], 4)
        bad = c.score(self.items, ["{}"] * 112)
        self.assertEqual(bad["paired_success"], 0)
        self.assertEqual(bad["arms"]["repaired"][0]["invalid"], 8)
        with self.assertRaises(ValueError):
            c.score(self.items, answers[:-1])
        with self.assertRaises(ValueError):
            c.score(self.items[:-1], answers[:-1])
        with self.assertRaises(ValueError):
            c.score(self.items[:-1] + [self.items[0]], answers)

    def test_output_contract(self):
        raw = self.items[0][-1]
        for text in (
            "{}",
            "[]",
            '{"then":"?","then":"?","now":"?","pick":"?"}',
            '{"then":"?","now":"?","pick":"Q"}',
        ):
            self.assertIsNone(c.parse(raw, text))

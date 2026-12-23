import json
import tempfile
import unittest
from pathlib import Path

from experiments import twins as t


class TwinTests(unittest.TestCase):
    def test_publication_counts(self):
        from experiments.scaling import burst

        report = burst(4)
        self.assertEqual((report["singles"], report["batch"]), (4, 1))
        self.assertGreater(report["separate_bytes"], report["batch_bytes"])

    def test_scaling_measurement(self):
        from experiments.scaling import measure

        small, large = measure((1, 2))
        self.assertGreater(large["published"], small["published"])
        self.assertEqual(small["growth"], large["growth"])
        self.assertEqual(large["published"], large["before"] + large["growth"])

    def test_counterbalance_and_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            for i in range(8):
                journal = t.build(Path(folder), i)
                self.assertEqual(journal.diff("east", "west")["context"], {})
                delta = journal.diff("east", "west")["events"]
                self.assertEqual([r["row"] for r in delta], [3])
                a, b = delta[0]["left"].copy(), delta[0]["right"].copy()
                self.assertNotEqual(a.pop("value"), b.pop("value"))
                self.assertEqual(a, b)
                left = t.visit(journal, "east")
                right = t.visit(left, "west")
                self.assertEqual(t.last(left), t.last(right))
                first = t.wire(i, "return", t.observations(left, 4))
                second = t.wire(i, "return", t.observations(right, 4))
                self.assertNotEqual(first, second)
                self.assertEqual(
                    first.replace(b"FAIL", b"PASS"), second.replace(b"FAIL", b"PASS")
                )
                self.assertNotIn(b"east", first)
                self.assertNotIn(b"west", second)
                self.assertNotIn(
                    b"prior", json.loads(first)["messages"][1]["content"].encode()
                )

    def test_assessment(self):
        self.assertEqual(t.expected(0, "east", "learn"), ("amber", "C"))
        self.assertEqual(t.expected(0, "west", "return"), ("round", "K"))
        self.assertEqual(t.expected(0, "east", "return"), ("amber", "M"))
        self.assertEqual(t.expected(0, "west", "audit"), t.expected(0, "east", "audit"))
        good = '{"trait":"amber","pick":"M"}'
        self.assertEqual(t.parse(0, "return", good), ("amber", "M"))
        for text in [
            good + " extra",
            good.replace('"pick"', '"pick":"K","pick"'),
            good.replace("amber", "illegal"),
            good.replace('"M"', "false"),
        ]:
            self.assertIsNone(t.parse(0, "return", text))
        for stage in ["learn", "late", "return"]:
            for i in range(8):
                a, b = [t.expected(i, arm, stage) for arm in t.ARMS]
                self.assertNotEqual(a[0], b[0])
                self.assertNotEqual(a[1], b[1])
                for trait, pick in (a, b):
                    self.assertEqual(
                        stage != "return", trait in t.candidates(i, stage)[pick].split()
                    )

    def test_protocol(self):
        calls = []

        def receive(body):
            calls.append(json.loads(body)["messages"][1]["content"])
            return '{"trait":"?","pick":"?"}'

        with tempfile.TemporaryDirectory() as folder:
            t.develop(Path(folder), 0, "east", receive)
            self.assertEqual([len(json.loads(x)["trials"]) for x in calls], [2, 3, 4])
            self.assertNotIn("notebook", calls[-1])
        with tempfile.TemporaryDirectory() as folder:
            t.develop(Path(folder), 0, "west", receive)
            self.assertEqual(calls[0], calls[3])
            self.assertNotEqual(calls[1], calls[4])

    def test_repeat_switch_and_controls(self):
        from hashlib import sha256

        with tempfile.TemporaryDirectory() as folder:
            db = t.build(Path(folder), 0)
            notes = ["amber", "round"]
            drafts = t.proposals(db, notes)
            pins = [sha256(d).hexdigest() for d in drafts]
            calls = []
            with self.assertRaises(ValueError):
                t.revisit(db, 0, notes, pins[::-1], calls.append)
            self.assertFalse(calls)
            t.revisit(t.Timeline.open(db.path), 0, notes, pins, calls.append)
            self.assertEqual(len(calls), 12)
            self.assertEqual(calls[0::2][:3], [calls[0]] * 3)
            self.assertEqual(calls[1::2][:3], [calls[1]] * 3)
            self.assertEqual(calls[6], calls[7])
            self.assertNotEqual(calls[8], calls[9])
            self.assertNotIn("notebook", json.loads(calls[0])["messages"][1]["content"])
            self.assertIn(
                "final audit", json.loads(calls[-1])["messages"][1]["content"]
            )

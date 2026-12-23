import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agentsave import Timeline, store, timeline


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.state = {
            "identity": "Inspector",
            "working": "First",
            "tasks": [],
            "events": [],
        }
        self.root = Timeline.create(self.dir / "run.atime", self.state)
        self.changes = [
            {"working": "Second", "tasks": ["look"]},
            {"working": "Third"},
            {"tasks": []},
        ]

    def test_only_new_nodes_encoded_on_warm_path(self):
        a = self.root.record(self.changes[0])
        saved = a.status()
        with patch.object(store, "_encode", wraps=store._encode) as enc:
            b = a.branch("other", "@1").record(self.changes[1]).switch("main")
            self.assertEqual(enc.call_count, 1)
        self.assertEqual(saved, a.status())
        self.assertEqual(a.restore(), b.restore())
        self.assertEqual(Timeline.open(b.path, expected=b.revision).log(), b.log())

    def test_atomic_group_preserves_intermediate_snapshots(self):
        other = Timeline.create(self.dir / "control.atime", self.state)
        for update in self.changes:
            other = other.record(update)
        with patch.object(timeline, "_replace", wraps=timeline._replace) as write:
            db = self.root.record_many(self.changes)
            self.assertEqual(write.call_count, 1)
        self.changes[0]["tasks"].clear()
        self.assertEqual(db.path.read_bytes(), other.path.read_bytes())
        self.assertEqual(db.restore("@2")["tasks"], ["look"])
        restored = Timeline.open(db.path, expected=other.revision)
        self.assertEqual(db.status(), restored.status())
        for item in other.log():
            self.assertEqual(
                db.restore(item["node"], full=True),
                other.restore(item["node"], full=True),
            )
        with self.assertRaisesRegex(ValueError, "stale"):
            self.root.record_many(self.changes)

    def test_failed_batch_never_publishes_a_prefix(self):
        before = self.root.path.read_bytes()
        for bad in [
            None,
            [],
            {},
            [{}] * 256,
            [{}, {"working": 3}],
            [{"working": "changed"}, {"events": [{"forged": True}]}],
        ]:
            with self.assertRaises(ValueError):
                self.root.record_many(bad)
            self.assertEqual(self.root.path.read_bytes(), before)
        self.assertEqual(self.root.status()["nodes"], 1)
        self.assertEqual(self.root.record_many([{}]).status()["nodes"], 2)

    def test_warm_limits_and_disk_damage(self):
        from agentsave import _graph

        db = self.root.snapshot("first")
        with (
            patch.object(_graph, "MAX_STEPS", db.status()["steps"]),
            self.assertRaisesRegex(ValueError, "length"),
        ):
            db.switch("main")
        with (
            patch.object(_graph, "MAX_REPLAY", db._graph.cost),
            self.assertRaisesRegex(ValueError, "budget"),
        ):
            db.record({})
        raw = db.path.read_bytes()[:-1] + b"!"
        db.path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "damaged"):
            db.record_many([{}])
        self.assertEqual(raw, db.path.read_bytes())

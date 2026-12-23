import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, lineage, pages, schema, segments, store


def obs(value="D", source="dock"):
    return {
        "at": "2042-01-01T00:00:00Z",
        "topic": "route",
        "value": value,
        "source": source,
        "reason": "météo",
    }


class GroupWrites(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.state = {
            "identity": "pilot",
            "working": "map",
            "tasks": ["go"],
            "events": [obs(), obs()],
        }
        self.tip = Segments.create(self.d / "lab.aseg", self.state)
        self.pin = self.tip.revision
        self.root = self.tip.root
        self.head = self.root / "main.head"
        self.updates = [
            {"working": "new", "events": [obs("L", "correction:1")]},
            {},
            {"tasks": [], "events": [obs("D", "correction:3"), obs("F", "scout")]},
            {"events": []},
            {"working": "done"},
        ]

    def group(self):
        return self.tip.record_many(self.updates, expected=self.pin)

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.root.iterdir()}

    def test_identical_nodes_checkpoints_and_export(self):
        ref = Segments.create(self.d / "reference", self.state)
        for delta in self.updates:
            ref = ref.record(delta)
        with patch.object(segments, "_advance", wraps=segments._advance) as advance:
            end = self.group()
        self.assertEqual(advance.call_count, 1)
        self.assertEqual(
            self.snapshot(), {p.name: p.read_bytes() for p in ref.root.iterdir()}
        )
        self.assertEqual((ref.revision, ref.checkpoint), (end.revision, end.checkpoint))
        self.updates[0]["events"][0]["value"] = "lost"
        self.updates[2]["tasks"].append("later")
        self.assertEqual(ref.restore(), end.restore())
        self.assertEqual(self.tip.restore()["events"], self.state["events"])
        ref.export(self.d / "a")
        Segments.open(self.root, "main", expected=ref.revision).export(self.d / "b")
        self.assertEqual((self.d / "a").read_bytes(), (self.d / "b").read_bytes())

    def test_packed_corrections_and_duplicate_are_separate(self):
        old = self.tip.branch("side")
        end = self.group()
        pages.pack(self.root, "main", expected=end.revision)
        file = self.d / "x.alink"
        pin = lineage.build(self.root, "main", file, expected=end.revision)
        for row, expected in [(1, [1, 3, 4]), (2, [2]), (3, [1, 3, 4]), (4, [1, 3, 4])]:
            trace = lineage.trace(
                self.root, "main", file, row=row, expected=end.revision, index_pin=pin
            )
            self.assertEqual(
                trace["history"],
                [{"row": k, "event": end.restore()["events"][k - 1]} for k in expected],
            )
        self.assertEqual(
            old.restore(), Segments.open(self.root, "side", expected=self.pin).restore()
        )
        later = end.record_many([{"tasks": ["stop"]}], expected=end.revision)
        with self.assertRaisesRegex(ValueError, "stale"):
            lineage.trace(
                self.root, "main", file, row=1, expected=end.revision, index_pin=pin
            )
        self.assertEqual(later.restore()["events"], end.restore()["events"])

    def test_shape_stale_and_held_pin(self):
        before = self.snapshot()
        for bad in ([], (), {}, [None], [{"events": ()}], [{"identity": "new"}]):
            with self.assertRaises(ValueError):
                self.tip.record_many(bad, expected=self.pin)
        for wrong in (None, "", self.tip.checkpoint):
            with self.assertRaises(ValueError):
                self.tip.record_many([{}], expected=wrong)
        self.assertEqual(self.snapshot(), before)
        self.tip.record({})
        final = self.snapshot()
        with self.assertRaisesRegex(ValueError, "stale"):
            self.group()
        self.assertEqual(self.snapshot(), final)

    def test_reject_before_staging_even_when_later_replaced(self):
        before = self.snapshot()
        bads = [
            {"events": [obs(source="inherited:path")]},
            {"tasks": [""]},
            {"working": False},
            {"events": [dict(obs(), at="2041-12-31T23:00:00Z")]},
            {"events": [obs("ü" * 32768)]},
        ]
        for bad in bads:
            with self.assertRaises(ValueError):
                self.tip.record_many(
                    [{}, bad, {"working": "valid", "tasks": []}], expected=self.pin
                )
            self.assertEqual(before, self.snapshot())
        with (
            patch.object(schema, "MAX_HEADER", 800),
            self.assertRaisesRegex(ValueError, "manifest too large"),
        ):
            self.tip.record_many(
                [{}, {"working": "x" * 800}, {"working": ""}], expected=self.pin
            )
        self.assertEqual(before, self.snapshot())

    def test_bounds_are_cumulative(self):
        before = self.snapshot()
        with (
            patch.object(segments, "MAX_NODES", len(self.updates)),
            self.assertRaises(ValueError),
        ):
            self.group()
        with patch.object(schema, "MAX_EVENTS", 4), self.assertRaises(ValueError):
            self.group()
        with patch.object(schema, "MAX_BODY", 1000):
            with self.assertRaisesRegex(ValueError, "oversize chain"):
                self.group()
            extra = obs("v" * 360)
            base = sum(len(store._line(row)) for row in self.state["events"])
            length = len(store._line(extra))
            self.assertLessEqual(base + length, schema.MAX_BODY)
            self.assertGreater(base + 2 * length, schema.MAX_BODY)
            with self.assertRaisesRegex(ValueError, "event or archive too large"):
                self.tip.record_many([{"events": [extra]}] * 2, expected=self.pin)
        self.assertEqual(before, self.snapshot())
        with (
            patch.object(segments, "MAX_NODES", 1 + len(self.updates)),
            patch.object(schema, "MAX_EVENTS", 5),
        ):
            self.assertEqual(self.group().restore()["event_count"], 5)

    def test_old_handle_not_authoritative_and_conflicts_not_overwritten(self):
        self.tip._state["events"].clear()
        row = self.updates[0]["events"][0]
        conflict = self.root / (store._digest(store._line(row)) + ".row")
        conflict.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "damaged shared"):
            self.group()
        self.assertEqual(conflict.read_bytes(), b"other")
        self.assertEqual(self.head.read_bytes(), store._line(self.pin))
        conflict.unlink()
        self.assertEqual(self.group().restore()["events"][:2], self.state["events"])

    def test_unrelated_damage_and_shared_damage(self):
        other = self.tip.branch("other")
        side = self.tip.branch("side").record({"events": [obs("side")]})
        self.root.joinpath(side.revision + ".node").unlink()
        end = self.group()
        self.root.joinpath(store._digest(store._line(obs())) + ".row").unlink()
        for view in (end, other):
            with self.assertRaisesRegex(ValueError, "missing or damaged"):
                view.record_many([{}], expected=view.revision)
            self.assertEqual(
                (view.root / (view.name + ".head")).read_bytes(),
                store._line(view.revision),
            )
        (end.root / (end.revision + ".node")).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "damaged node"):
            end.record_many([{}], expected=end.revision)

    def test_damaged_staging_cannot_publish(self):
        blob = segments._blob

        def corrupt(root, raw, suffix):
            key = blob(root, raw, suffix)
            if suffix == ".row":
                (root / (key + suffix)).write_bytes(b"wrong")
            return key

        with (
            patch.object(segments, "_blob", corrupt),
            self.assertRaisesRegex(ValueError, "missing or damaged"),
        ):
            self.group()
        self.assertEqual(self.head.read_bytes(), store._line(self.pin))
        self.assertEqual(
            Segments.open(self.root, "main", expected=self.pin).restore(),
            self.tip.restore(),
        )

    def test_competing_writer(self):
        def writer(batch):
            try:
                return self.group() if batch else self.tip.record({"tasks": ["one"]})
            except ValueError as exc:
                self.assertIn("stale", str(exc))

        with ThreadPoolExecutor(2) as pool:
            winners = [t for t in pool.map(writer, [True, False]) if t]
        self.assertEqual(len(winners), 1)
        winner = winners[0]
        self.assertEqual(
            Segments.open(self.root, "main", expected=winner.revision).restore(),
            winner.restore(),
        )

    def test_sync_faults_and_retry_only_from_known_old_revision(self):
        sync, replace = os.fsync, os.replace
        with patch.object(os, "fsync", side_effect=OSError), self.assertRaises(OSError):
            self.group()
        self.assertEqual(self.head.read_bytes(), store._line(self.pin))
        replaced = False

        def swap(*args):
            nonlocal replaced
            replace(*args)
            replaced = True

        def fault(fd):
            if replaced:
                raise OSError("late")
            sync(fd)

        with (
            patch.object(os, "replace", swap),
            patch.object(os, "fsync", fault),
            self.assertRaisesRegex(OSError, "late"),
        ):
            self.group()
        self.assertTrue(replaced)
        self.assertEqual(Segments.open(self.root, "main").restore()["working"], "done")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.group()

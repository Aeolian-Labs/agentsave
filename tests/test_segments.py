import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from agentsave import Timeline, restore, store
from agentsave.segments import Segments


def event(n):
    return {
        "at": f"2041-01-{n:02}T00:00:00Z",
        "topic": "route",
        "value": str(n),
        "source": "dock",
        "reason": "log",
    }


class Segmented(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.root = self.d / "lab.aseg"
        self.state = {
            "identity": "i",
            "working": "w",
            "tasks": ["first"],
            "events": [event(1)],
        }
        self.first = Segments.create(self.root, self.state)

    def test_export_and_one_cold_encode(self):
        t = Timeline.create(self.d / "t", self.state)
        b = self.first
        for i in range(2, 9):
            delta = {"events": [event(i)], "working": str(i)}
            b = b.record(delta)
            t = t.record(delta)
            self.assertEqual(b.checkpoint, t.status()["id"])
        with patch.object(store, "_encode", wraps=store._encode) as encode:
            b = Segments.open(self.root, "main", expected=b.revision)
            self.assertEqual(encode.call_count, 1)
        self.assertEqual(b.restore(), t.restore(full=True))
        self.assertEqual(b.export(self.d / "x"), t.export(self.d / "y"))
        self.assertEqual((self.d / "x").read_bytes(), (self.d / "y").read_bytes())
        self.assertEqual(restore(self.d / "x", full=True), b.restore())

    def test_branch_sharing_isolation_and_stale(self):
        first = self.first
        old = first.revision
        a = first.record({"tasks": [], "events": [event(2)]})
        other = first.branch("other").record({"working": "elsewhere"})
        self.assertEqual(other.restore()["tasks"], ["first"])
        self.assertEqual(len(list(self.root.glob("*.row"))), 2)
        with self.assertRaisesRegex(ValueError, "stale"):
            first.record({"working": "conflict"})
        with self.assertRaises(ValueError):
            Segments.open(self.root, "main", expected=old)
        with self.assertRaises(FileExistsError):
            first.branch("main")
        with self.assertRaises(ValueError):
            first.branch("../oops")
        self.assertEqual(
            Segments.open(self.root, "main", expected=a.revision).restore(), a.restore()
        )
        snapshot = a.restore()
        snapshot["events"].clear()
        self.assertEqual(len(a.restore()["events"]), 2)

    def test_two_writers(self):
        def write(value):
            try:
                return self.first.record({"working": value}).revision
            except ValueError as e:
                self.assertIn("stale", str(e))

        with ThreadPoolExecutor(2) as pool:
            winners = [v for v in pool.map(write, ["a", "b"]) if v]
        self.assertEqual(len(winners), 1)
        Segments.open(self.root, "main", expected=winners[0])

    def test_crash_before_head_and_after_replace(self):
        b = self.first
        with (
            patch("agentsave.segments.os.replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            b.record({"working": "later"})
        self.assertEqual(
            Segments.open(self.root, "main", expected=b.revision).restore(), b.restore()
        )
        import os

        real = os.replace
        with (
            patch(
                "agentsave.segments.os.replace",
                side_effect=lambda *args: (real(*args), self.fail_after()),
            ),
            self.assertRaises(OSError),
        ):
            b.record({"working": "later"})
        self.assertEqual(Segments.open(self.root, "main").restore()["working"], "later")
        with self.assertRaises(ValueError):
            b.record({"working": "lost"})

    @staticmethod
    def fail_after():
        raise OSError("after publication")

    def test_damaged_base_cannot_advance(self):
        row = next(self.root.glob("*.row"))
        row.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.first.record({"working": "new"})
        with self.assertRaises(ValueError):
            Segments.open(self.root, "main")
        self.assertFalse((self.d / "out").exists())

    def test_sync_faults_before_and_after_head(self):
        import os
        import stat

        sync = os.fsync

        def exercise(after):
            replaced = False
            real = os.replace

            def replace(*args):
                nonlocal replaced
                real(*args)
                replaced = True

            def fail(fd):
                if after == replaced and after == stat.S_ISDIR(os.fstat(fd).st_mode):
                    raise OSError("fault")
                sync(fd)

            with (
                patch("agentsave.segments.os.replace", side_effect=replace),
                patch("agentsave.segments.os.fsync", side_effect=fail),
                self.assertRaises(OSError),
            ):
                self.first.record({"events": [event(2)]})
            self.assertEqual(replaced, after)
            self.assertEqual(
                Segments.open(self.root, "main").restore()["event_count"],
                2 if after else 1,
            )

        exercise(False)
        exercise(True)

    def test_damage_to_shared_prefix_and_unrelated_sibling(self):
        side = self.first.branch("side").record({"events": [event(3)]})
        main = self.first.record({"events": [event(2)]})

        def remove(n):
            (self.root / (store._digest(store._line(event(n))) + ".row")).unlink()

        remove(3)
        self.assertEqual(
            Segments.open(self.root, "main", expected=main.revision).restore(),
            main.restore(),
        )
        with self.assertRaises(ValueError):
            Segments.open(self.root, "side", expected=side.revision)
        remove(1)
        with self.assertRaises(ValueError):
            Segments.open(self.root, "main", expected=main.revision)

    def test_bounds_and_links(self):
        with patch("agentsave.segments.MAX_NODES", 1), self.assertRaises(ValueError):
            self.first.record({})
        with self.assertRaises(ValueError):
            self.first.record({"identity": "different"})
        with self.assertRaises(ValueError):
            self.first.record({"events": [dict(event(2), source="inherited:x")]})
        link = self.d / "alias"
        link.symlink_to(self.root)
        with self.assertRaises((OSError, ValueError)):
            Segments.open(link, "main")
        head = self.root / "main.head"
        head.rename(self.d / "orig")
        head.symlink_to(self.d / "orig")
        with self.assertRaises(OSError):
            Segments.open(self.root, "main")

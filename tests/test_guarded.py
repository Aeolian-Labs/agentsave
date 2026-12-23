import tempfile
import unittest
from pathlib import Path

from agentsave import Segments, store
from agentsave import guarded as g
from agentsave.recovery import repair


def event(value, source="log"):
    return {
        "source": source,
        "at": "2041-01-01T00:00:00Z",
        "topic": "score",
        "value": value,
        "reason": "measured",
    }


class Guarded(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = d = Path(tmp.name)
        self.w = d / "w.awit"
        self.a = d / "a.authority"
        self.b = d / "b.authority"
        self.dest = d / "out.asav"
        self.source = d / "old.asav"
        self.first = Segments.create(
            d / "a.aseg",
            {
                "identity": "i",
                "working": "",
                "tasks": [],
                "events": [event("D"), event("F")],
            },
        )
        self.first.export(self.source)
        self.tip = self.first

    def hole(self, n):
        e = self.tip.restore()["events"][n - 1]
        p = self.tip.root / (store._digest(store._line(e)) + ".row")
        p.unlink()
        return p

    def issue(self, grants, previous=None):
        return g.issue(
            self.tip.root,
            "main",
            self.a if previous is None else self.b,
            self.w,
            expected=self.tip.revision,
            source=self.source,
            ancestor=self.first.revision,
            grants=grants,
            previous=previous,
        )

    def test_fresh_consent_required_after_return(self):
        old = self.issue({1: 1})
        self.tip = self.first.record(
            {"events": [event("L", "correction:1"), event("D", "correction:3")]}
        )
        with self.assertRaisesRegex(ValueError, "superseded"):
            self.issue({1: 1}, old)
        pin = self.issue({1: 4}, old)
        gone = self.hole(1)
        with self.assertRaisesRegex(ValueError, "witness"):
            g.repair(self.a, self.w, self.dest, expected=old, row=1)
        with self.assertRaises(ValueError):
            repair(self.b, self.source, self.dest, expected=pin)
        self.assertFalse(self.dest.exists())
        got = g.repair(self.b, self.w, self.dest, expected=pin, row=1)
        self.assertEqual(got["corrections"], [[1, 3], [3, 4]])
        self.assertEqual(got["version"], 4)
        self.assertEqual(
            g.reopen(self.b, self.w, self.dest, expected=pin, row=1), self.tip.restore()
        )
        self.assertFalse(gone.exists())

    def test_withdraw_one_after_loss(self):
        old = self.issue({1: 1, 2: 2})
        self.hole(1)
        new = g.withdraw(self.a, self.w, self.b, expected=old, row=2)
        g.repair(self.b, self.w, self.dest, expected=new, row=1)
        c = self.d / "c.authority"
        pin = g.withdraw(self.b, self.w, c, expected=new, row=1)
        for a, pin2 in [(self.a, old), (self.b, new), (c, pin)]:
            with self.assertRaises(ValueError):
                g.reopen(a, self.w, self.dest, expected=pin2, row=1)
            with self.assertRaises(ValueError):
                g.repair(a, self.w, self.d / "leak", expected=pin2, row=1)
        self.assertFalse((self.d / "leak").exists())

    def test_rollback_boundary(self):
        pin = self.issue({1: 1, 2: 2})
        self.hole(1)
        head = self.w / "latest.head"
        older = head.read_bytes()
        g.repair(self.a, self.w, self.dest, expected=pin, row=1)
        new = g.withdraw(self.a, self.w, self.b, expected=pin, row=1)
        with self.assertRaises(ValueError):
            g.reopen(self.b, self.w, self.dest, expected=new, row=2)
        with self.assertRaises(ValueError):
            g.repair(self.a, self.w, self.d / "denied", expected=pin, row=1)
        current = head.read_bytes()
        head.unlink()
        with self.assertRaises(FileNotFoundError):
            g.repair(self.a, self.w, self.d / "denied", expected=pin, row=1)
        self.assertFalse((self.d / "denied").exists())
        head.write_bytes(older)
        with self.assertRaises(ValueError):
            g.repair(self.b, self.w, self.d / "blocked", expected=new, row=2)
        # Limit: rolling back *every* reference still fools the verifier.
        g.repair(self.a, self.w, self.d / "rewound", expected=pin, row=1)
        head.write_bytes(current)
        with self.assertRaises(ValueError):
            g.reopen(self.a, self.w, self.d / "rewound", expected=pin, row=1)

    def test_changed_elsewhere_and_wrong_scope(self):
        self.tip = self.tip.record({"events": [event("X", "correction:2")]})
        pin = self.issue({1: 1, 2: 3})
        self.hole(1)
        for row in [True, False, -1, 1.0, "1", 2, 3]:
            with self.assertRaises(ValueError):
                g.repair(self.a, self.w, self.dest, expected=pin, row=row)
        g.repair(self.a, self.w, self.dest, expected=pin, row=1)
        new = g.withdraw(self.a, self.w, self.b, expected=pin, row=2)
        self.assertEqual(
            g.reopen(self.b, self.w, self.dest, expected=new, row=1), self.tip.restore()
        )
        self.hole(2)
        with self.assertRaises(ValueError):
            g.repair(self.b, self.w, self.d / "multi", expected=new, row=1)
        self.assertFalse((self.d / "multi").exists())

    def test_stale_writer_and_file_replacement(self):
        pin = self.issue({1: 1})
        new = self.issue({1: 1}, pin)
        with self.assertRaises(ValueError):
            g.withdraw(self.a, self.w, self.d / "c", expected=pin, row=1)
        self.hole(1)
        raw = self.source.read_bytes()
        self.source.unlink()
        self.source.write_bytes(raw)
        with self.assertRaises(ValueError):
            g.repair(self.b, self.w, self.dest, expected=new, row=1)
        self.assertFalse(self.dest.exists())

    def test_cannot_move_witness_to_another_branch(self):
        pin = self.issue({1: 1})
        self.first.branch("fork")
        with self.assertRaisesRegex(ValueError, "scope"):
            g.issue(
                self.tip.root,
                "fork",
                self.b,
                self.w,
                expected=self.tip.revision,
                source=self.source,
                ancestor=self.first.revision,
                grants={1: 1},
                previous=pin,
            )

    def test_guarded_restart_and_proof(self):
        import subprocess
        import sys

        pin = self.issue({1: 1, 2: 2})
        self.hole(1)
        g.repair(self.a, self.w, self.dest, expected=pin, row=1)
        caller = 'from agentsave.guarded import reopen;import sys;print(reopen(*sys.argv[1:4],expected=sys.argv[4],row=1)["id"])'
        p = subprocess.run(
            [sys.executable, "-BS", "-c", caller, self.a, self.w, self.dest, pin],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(p.stdout.strip(), self.tip.checkpoint)
        with self.assertRaises(FileExistsError):
            g.repair(self.a, self.w, self.dest, expected=pin, row=1)
        cloned = self.d / "cloned"
        cloned.write_bytes(self.dest.read_bytes())
        with self.assertRaises(FileNotFoundError):
            g.reopen(self.a, self.w, cloned, expected=pin, row=1)
        (use,) = self.w.glob("*.use")
        use.unlink()
        with self.assertRaises(FileNotFoundError):
            g.reopen(self.a, self.w, self.dest, expected=pin, row=1)

    def test_one_scope_and_no_downgrade(self):
        pin = self.issue({1: 1})
        self.hole(1)
        with self.assertRaises(ValueError):
            g.repair(self.a, self.w, self.w / "injected", expected=pin, row=1)
        with self.assertRaises(ValueError):
            g.repair(self.a, self.w, self.tip.root / "injected", expected=pin, row=1)
        with self.assertRaises(ValueError):
            g.repair(self.a, self.w, self.dest, expected="0" * 64, row=1)
        with self.assertRaises(ValueError):
            g.repair(self.a, self.w, self.dest, expected=pin, row=2)
        self.assertFalse(self.dest.exists())

    def test_ambiguous_publication_holds(self):
        from unittest.mock import patch

        pin = self.issue({1: 1})
        self.hole(1)
        orig = store._publish

        def drop(path, chunks):
            if path.suffix == ".use":
                raise OSError("fault")
            return orig(path, chunks)

        with (
            patch.object(store, "_publish", drop),
            self.assertRaisesRegex(OSError, "fault"),
        ):
            g.repair(self.a, self.w, self.dest, expected=pin, row=1)
        self.assertTrue(self.dest.exists())
        with self.assertRaises(FileNotFoundError):
            g.reopen(self.a, self.w, self.dest, expected=pin, row=1)

    def test_permission_update_serialization(self):
        import fcntl
        import os
        from unittest.mock import patch

        pin = self.issue({1: 1})
        self.hole(1)
        orig = store._publish
        checked = []

        def publish(path, chunks):
            fd = os.open(self.w, os.O_DIRECTORY | os.O_RDONLY)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                checked.append(path.suffix)
            finally:
                os.close(fd)
            return orig(path, chunks)

        with patch.object(store, "_publish", publish):
            g.repair(self.a, self.w, self.dest, expected=pin, row=1)
        self.assertEqual(checked, [".asav", ".use"])
        g.withdraw(self.a, self.w, self.b, expected=pin, row=1)

    def test_withdrawal_restart_after_permit_publication(self):
        import subprocess
        import sys

        pin = self.issue({1: 1, 2: 2})
        gap = self.hole(1)
        g.repair(self.a, self.w, self.dest, expected=pin, row=1)
        child = '''
import os, sys
from pathlib import Path
from agentsave import guarded, store
policy, witness, new, pin = sys.argv[1:]
publish = store._publish

def stop(path, chunks):
    publish(path, chunks)
    if path == Path(new):
        os._exit(71)

store._publish = stop
guarded.withdraw(policy, witness, new, expected=pin, row=1)
'''
        p = subprocess.run(
            [sys.executable, "-BS", "-c", child, self.a, self.w, self.b, pin],
            check=False,
            timeout=30,
        )
        self.assertEqual(p.returncode, 71)
        self.assertTrue(self.b.exists())
        with self.assertRaisesRegex(ValueError, "stale witness"):
            g.reopen(self.a, self.w, self.dest, expected=pin, row=1)
        with self.assertRaisesRegex(ValueError, "stale witness"):
            g.repair(self.a, self.w, self.d / "other", expected=pin, row=1)
        self.assertFalse((self.d / "other").exists())
        self.assertFalse(gap.exists())
        receipt = self.b.stat()
        fresh = g.finish_withdrawal(self.a, self.w, self.b, expected=pin, row=1)
        self.assertEqual(self.b.stat().st_ctime_ns, receipt.st_ctime_ns)
        self.assertEqual(fresh, store._digest(self.b.read_bytes()))
        with self.assertRaisesRegex(ValueError, "not granted"):
            g.reopen(self.b, self.w, self.dest, expected=fresh, row=1)

    def test_finish_only_the_exact_committed_withdrawal(self):
        from unittest.mock import patch

        pin = self.issue({1: 1, 2: 2})
        self.hole(2)
        g.repair(self.a, self.w, self.dest, expected=pin, row=2)
        old_head = (self.w / "latest.head").read_bytes()
        with self.assertRaises(ValueError):
            g.finish_withdrawal(self.a, self.w, self.b, expected=pin, row=1)
        self.assertEqual((self.w / "latest.head").read_bytes(), old_head)
        self.assertFalse(self.b.exists())
        with (
            patch.object(store, "_publish", side_effect=OSError("publication cut")),
            self.assertRaisesRegex(OSError, "publication cut"),
        ):
            g.withdraw(self.a, self.w, self.b, expected=pin, row=1)
        head = (self.w / "latest.head").read_bytes()
        self.assertNotEqual(head, old_head)
        self.assertFalse(self.b.exists())
        for row, expected in [(2, pin), (1, "0" * 64), (True, pin)]:
            with self.assertRaises(ValueError):
                g.finish_withdrawal(self.a, self.w, self.b, expected=expected, row=row)
            self.assertFalse(self.b.exists())
        with self.assertRaises(ValueError):
            g.finish_withdrawal(self.a, self.w, self.w / "new", expected=pin, row=1)
        self.b.write_bytes(b"unrelated")
        with self.assertRaises(ValueError):
            g.finish_withdrawal(self.a, self.w, self.b, expected=pin, row=1)
        self.assertEqual(self.b.read_bytes(), b"unrelated")
        c = self.d / "fresh.authority"
        fresh = g.finish_withdrawal(self.a, self.w, c, expected=pin, row=1)
        self.assertEqual((self.w / "latest.head").read_bytes(), head)
        self.assertEqual(
            g.reopen(c, self.w, self.dest, expected=fresh, row=2), self.tip.restore()
        )
        g.withdraw(c, self.w, self.d / "last.authority", expected=fresh, row=2)
        with self.assertRaises(ValueError):
            g.finish_withdrawal(self.a, self.w, c, expected=pin, row=1)

    def test_destination_conflict_does_not_start_withdrawal(self):
        pin = self.issue({1: 1})
        self.b.write_bytes(b"taken")
        old_head = (self.w / "latest.head").read_bytes()
        with self.assertRaises(FileExistsError):
            g.withdraw(self.a, self.w, self.b, expected=pin, row=1)
        self.assertEqual(self.b.read_bytes(), b"taken")
        self.assertEqual((self.w / "latest.head").read_bytes(), old_head)

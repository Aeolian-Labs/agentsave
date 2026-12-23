import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, guarded, requester, store


def event(n, value, source="log"):
    return {
        "at": f"2042-01-{n:02d}T12:00:00Z",
        "value": value,
        "topic": "route",
        "reason": "inspection",
        "source": source,
    }


class Requester(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = d = Path(tmp.name)
        self.w, self.book = d / "service.awit", d / "host.areq"
        self.a, self.b = d / "a.authority", d / "b.authority"
        self.out = d / "first.asav"
        self.root = d / "s.aseg"
        first = Segments.create(
            self.root,
            {
                "identity": "i",
                "tasks": [],
                "working": "",
                "events": [event(1, "D"), event(2, "F")],
            },
        )
        old = d / "old.asav"
        first.export(old)
        tip = first.record(
            {"events": [event(3, "L", "correction:1"), event(4, "D", "correction:3")]}
        )
        self.state = tip.restore()
        self.pin = guarded.issue(
            self.root,
            "main",
            self.a,
            self.w,
            expected=tip.revision,
            source=old,
            ancestor=first.revision,
            grants={1: 4, 2: 2},
            previous=None,
        )
        requester.enroll(self.book, self.a, self.w, expected=self.pin)
        self.head = self.w / "latest.head"
        self.baseline = self.head.read_bytes()
        self.local = self.book / "latest.head"
        self.args = self.book, self.a, self.w
        self.gap = self.root / (store._digest(store._line(event(1, "D"))) + ".row")
        self.gap.unlink()
        requester.repair(*self.args, self.out, expected=self.pin, row=1)
        self.assertEqual(
            requester.reopen(*self.args, self.out, expected=self.pin, row=1), self.state
        )

    def blocked(self):
        fresh = self.d / "fresh.asav"
        for action, path in [(requester.reopen, self.out), (requester.repair, fresh)]:
            with self.assertRaisesRegex(ValueError, "requester"):
                action(*self.args, path, expected=self.pin, row=1)
        self.assertFalse(fresh.exists())
        self.assertFalse(self.gap.exists())

    def interrupt(self, row):
        publish = store._publish

        def cut(path, chunks):
            if path == self.b:
                raise OSError("permit cut")
            publish(path, chunks)

        with (
            patch.object(store, "_publish", cut),
            self.assertRaisesRegex(OSError, "permit cut"),
        ):
            requester.withdraw(*self.args, self.b, expected=self.pin, row=row)
        self.assertNotEqual(self.head.read_bytes(), self.baseline)
        self.assertFalse(self.b.exists())

    def test_missing_ack_then_witness_rewind(self):
        self.interrupt(1)
        self.head.write_bytes(self.baseline)
        # Same save under the older boundary really is admitted after this replay.
        self.assertEqual(
            guarded.reopen(self.a, self.w, self.out, expected=self.pin, row=1),
            self.state,
        )
        self.blocked()

    def test_known_conflict_before_intent(self):
        before = self.local.read_bytes()
        self.b.write_bytes(b"owned")
        with self.assertRaises(FileExistsError):
            requester.withdraw(*self.args, self.b, expected=self.pin, row=1)
        self.assertEqual(self.local.read_bytes(), before)
        self.assertEqual(self.head.read_bytes(), self.baseline)
        self.assertEqual(self.b.read_bytes(), b"owned")

    def test_finish_interrupted_removal_once(self):
        self.interrupt(2)
        self.blocked()
        before = self.head.stat()
        for row in (1, True, 2.0):
            with self.assertRaises(ValueError):
                requester.reconcile(*self.args, self.b, expected=self.pin, row=row)
        self.assertFalse(self.b.exists())
        with patch.object(guarded, "withdraw", side_effect=AssertionError("resent")):
            new = requester.reconcile(*self.args, self.b, expected=self.pin, row=2)
            stats = [p.stat().st_ctime_ns for p in (self.b, self.local)]
            self.assertEqual(
                requester.reconcile(*self.args, self.b, expected=self.pin, row=2), new
            )
            self.assertEqual(
                [p.stat().st_ctime_ns for p in (self.b, self.local)], stats
            )
        self.assertEqual(self.head.stat().st_ctime_ns, before.st_ctime_ns)
        self.assertEqual(new, store._digest(self.b.read_bytes()))
        self.assertEqual(
            requester.reopen(self.book, self.b, self.w, self.out, expected=new, row=1),
            self.state,
        )
        current = self.d / "final.authority"
        last = requester.withdraw(
            self.book, self.b, self.w, current, expected=new, row=1
        )
        with self.assertRaisesRegex(ValueError, "not granted"):
            requester.reopen(self.book, current, self.w, self.out, expected=last, row=1)
        with self.assertRaisesRegex(ValueError, "requester"):
            requester.reconcile(*self.args, self.b, expected=self.pin, row=2)
        self.assertFalse(self.gap.exists())

    def test_pending_is_neither_receipt_nor_permission_to_resend(self):
        with (
            patch.object(guarded, "withdraw", side_effect=OSError("unsent")),
            self.assertRaisesRegex(OSError, "unsent"),
        ):
            requester.withdraw(*self.args, self.b, expected=self.pin, row=2)
        self.blocked()
        pending = self.local.read_bytes()
        with self.assertRaisesRegex(ValueError, "stale witness"):
            requester.reconcile(*self.args, self.b, expected=self.pin, row=2)
        with self.assertRaisesRegex(ValueError, "requester"):
            requester.withdraw(*self.args, self.b, expected=self.pin, row=2)
        self.assertFalse(self.b.exists())
        self.assertEqual(pending, self.local.read_bytes())
        self.assertEqual(self.head.read_bytes(), self.baseline)

    def test_pending_does_not_confirm_another_withdrawal(self):
        with (
            patch.object(guarded, "withdraw", side_effect=OSError("unsent")),
            self.assertRaises(OSError),
        ):
            requester.withdraw(*self.args, self.b, expected=self.pin, row=2)
        # Emulate a different operation at the service.
        guarded.withdraw(self.a, self.w, self.b, expected=self.pin, row=1)
        for n in (1, 2):
            with self.assertRaisesRegex(ValueError, "requester|stale witness"):
                requester.reconcile(
                    *self.args, self.d / "other", expected=self.pin, row=n
                )
        self.assertFalse((self.d / "other").exists())
        self.blocked()

    def test_ambiguous_permit_does_not_replace_or_confirm(self):
        self.interrupt(2)
        self.b.write_bytes(b"unrelated")
        with self.assertRaisesRegex(ValueError, "conflicting permit"):
            requester.reconcile(*self.args, self.b, expected=self.pin, row=2)
        self.assertEqual(self.b.read_bytes(), b"unrelated")
        self.blocked()
        alt = self.d / "alt.authority"
        new = requester.reconcile(*self.args, alt, expected=self.pin, row=2)
        self.assertEqual(
            requester.reopen(self.book, alt, self.w, self.out, expected=new, row=1),
            self.state,
        )

    def test_requester_custody(self):
        import json
        import shutil

        with self.assertRaises(FileExistsError):
            requester.enroll(*self.args, expected=self.pin)
        for path in (self.w / "bad", self.root / "bad"):
            with self.assertRaises(ValueError):
                requester.enroll(path, self.a, self.w, expected=self.pin)
            self.assertFalse(path.exists())
        with self.assertRaisesRegex(ValueError, "independent"):
            requester.withdraw(
                *self.args, self.book / "wrong", expected=self.pin, row=2
            )
        wrong = shutil.copytree(self.book, self.d / "copy.areq")
        with self.assertRaisesRegex(ValueError, "requester"):
            requester.reopen(wrong, self.a, self.w, self.out, expected=self.pin, row=1)
        record = self.book / (json.loads(self.local.read_bytes()) + ".request")
        record.write_bytes(b"damaged")
        self.blocked()
        record.unlink()
        with self.assertRaises(FileNotFoundError):
            requester.reopen(*self.args, self.out, expected=self.pin, row=1)
        self.local.unlink()
        with self.assertRaises(FileNotFoundError):
            requester.repair(*self.args, self.b, expected=self.pin, row=1)
        self.assertFalse(self.b.exists())

    def test_old_response_cannot_complete_a_new_request(self):
        new = requester.withdraw(*self.args, self.b, expected=self.pin, row=2)
        end = self.d / "end.authority"
        with (
            patch.object(guarded, "withdraw", return_value=new),
            self.assertRaisesRegex(ValueError, "unexpected withdrawal reply"),
        ):
            requester.withdraw(self.book, self.b, self.w, end, expected=new, row=1)
        with self.assertRaisesRegex(ValueError, "requester"):
            requester.reconcile(*self.args, self.b, expected=self.pin, row=2)
        self.assertFalse(end.exists())

    def test_lock_covers_publication_and_confirmation(self):
        import fcntl

        published = []
        publish = store._publish

        def check(path, chunks):
            fd = os.open(self.book, os.O_DIRECTORY | os.O_RDONLY)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)
            published.append(path.suffix)
            publish(path, chunks)

        with patch.object(store, "_publish", check):
            requester.repair(*self.args, self.d / "copy.asav", expected=self.pin, row=1)
            requester.withdraw(*self.args, self.b, expected=self.pin, row=2)
        self.assertEqual(
            published, [".asav", ".use", ".request", ".authority", ".request"]
        )

    def test_sync_failure_before_dispatch(self):
        original = os.fsync

        def fail(fd):
            if os.path.samestat(os.fstat(fd), self.book.stat()):
                raise OSError("intent sync")
            original(fd)

        with (
            patch.object(os, "fsync", fail),
            patch.object(guarded, "withdraw", side_effect=AssertionError("sent")),
            self.assertRaisesRegex(OSError, "intent sync"),
        ):
            requester.withdraw(*self.args, self.b, expected=self.pin, row=2)
        self.assertFalse(self.b.exists())
        self.assertEqual(self.head.read_bytes(), self.baseline)

    def test_confirmed_hold_survives_service_rewind_only(self):
        idle = self.local.read_bytes()
        new = requester.withdraw(*self.args, self.b, expected=self.pin, row=1)
        self.head.write_bytes(self.baseline)
        self.blocked()
        with self.assertRaisesRegex(ValueError, "stale witness"):
            requester.reconcile(*self.args, self.b, expected=self.pin, row=1)
        self.assertEqual(store._digest(self.b.read_bytes()), new)
        # Limit: the two independent heads and the host pin all go back together.
        self.local.write_bytes(idle)
        self.assertEqual(
            requester.reopen(*self.args, self.out, expected=self.pin, row=1), self.state
        )

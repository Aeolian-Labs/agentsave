"""Only a separately approved proposal can become a new checkpoint."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import agentsave


class WritebackTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name) / "parent.asav"
        self.child = self.parent.with_name("child.asav")
        fixture = Path(__file__).resolve().parents[1] / "examples/harbor.json"
        self.state = json.loads(fixture.read_bytes())
        self.pin = agentsave.save(self.parent, self.state)
        self.raw = b'{"value":"rail","reason":"A later inspection changed the route."}'
        self.meta = {
            "expected": self.pin,
            "topic": "route",
            "at": "2040-05-03T12:00:00Z",
        }

    def test_draft_has_host_provenance_and_no_effect(self):
        self.assertTrue(hasattr(agentsave, "propose"), "missing proposal API")
        before = self.parent.read_bytes()
        proposal = agentsave.propose(self.raw, **self.meta)
        self.assertIs(type(proposal), bytes)
        event = dict(
            json.loads(self.raw),
            at=self.meta["at"],
            topic="route",
            source="receiver-proposal",
        )
        self.assertEqual(
            json.loads(proposal),
            {"format": "AgentProposal/1", "parent": self.pin, "event": event},
        )
        self.assertEqual(self.parent.read_bytes(), before)
        self.assertEqual(list(self.parent.parent.iterdir()), [self.parent])

    def test_reply_cannot_set_source_scope_or_grant_permissions(self):
        data = json.loads(self.raw)
        for key in (
            "source",
            "topic",
            "at",
            "parent",
            "approved",
            "path",
            "tasks",
            "working",
            "identity",
            "tools",
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                agentsave.propose(
                    json.dumps({**data, key: "field"}).encode(), **self.meta
                )
        for raw in (
            b'{"value":"discard",' + self.raw[1:],
            b"{}",
            b"[]",
            b"\xff",
            self.raw.replace(b"rail", b"   "),
            self.raw + b" " * 65536,
            bytearray(self.raw),
        ):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                agentsave.propose(raw, **self.meta)
        for change in (
            {"topic": " "},
            {"topic": "x" * 65536},
            {"expected": None},
            {"at": "yesterday"},
        ):
            with self.subTest(key=list(change)), self.assertRaises(ValueError):
                agentsave.propose(self.raw, **{**self.meta, **change})
        self.assertFalse(self.child.exists())

    def test_reviewed_bytes_only_create_an_independent_child(self):
        self.assertTrue(hasattr(agentsave, "accept"), "missing acceptance API")
        draft = agentsave.propose(self.raw, **self.meta)
        approved = hashlib.sha256(draft).hexdigest()
        before = self.parent.read_bytes()
        pin = agentsave.accept(
            self.parent, self.child, draft, expected=self.pin, approved=approved
        )
        context = agentsave.restore(self.child, expected=pin, full=True)
        self.assertEqual(context["parent"], self.pin)
        self.assertEqual(
            context["events"], self.state["events"] + [json.loads(draft)["event"]]
        )
        self.assertEqual(context["summary"]["route"], "rail")
        for key in ("identity", "tasks", "working"):
            self.assertEqual(context[key], self.state[key])
        previous = agentsave.handoff(self.child, "route", source="field", expected=pin)
        self.assertEqual(
            json.loads(previous.payload)["evidence"], self.state["events"][0]
        )
        with self.assertRaises(FileExistsError):
            agentsave.accept(
                self.parent, self.child, draft, expected=self.pin, approved=approved
            )
        self.assertEqual(self.parent.read_bytes(), before)

    def test_changed_draft_wrong_pin_or_incomplete_parent_never_publishes(self):
        draft = agentsave.propose(self.raw, **self.meta)
        approved = hashlib.sha256(draft).hexdigest()
        other = self.parent.with_name("other.asav")
        other_pin = agentsave.fork(self.parent, other, {}, expected=self.pin)
        for path, pin, data, approval in [
            (self.parent, self.pin, draft, None),
            (self.parent, self.pin, draft, True),
            (self.parent, self.pin, draft.replace(b"rail", b"road"), approved),
            (other, self.pin, draft, approved),
            (other, other_pin, draft, approved),
        ]:
            with self.assertRaises(ValueError):
                agentsave.accept(
                    path, self.child, data, expected=pin, approved=approval
                )
            self.assertFalse(self.child.exists())
        self.parent.write_bytes(self.parent.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "changed evidence"):
            agentsave.accept(
                self.parent, self.child, draft, expected=self.pin, approved=approved
            )
        self.assertFalse(self.child.exists())

    def test_digest_alone_cannot_admit_an_invalid_draft(self):
        draft = agentsave.propose(self.raw, **self.meta)
        for bad in [
            draft.replace(b"receiver-proposal", b"field"),
            draft + b" ",
            draft.replace(b"12:00", b"08:00"),
            draft.replace(b"/1", b"/2"),
            b'{"tasks":[],' + draft[1:],
            b'{"event":{},' + draft[1:],
            draft.replace(b'"rail"', b"[]"),
            draft + b" " * 65536,
        ]:
            with self.assertRaises(ValueError):
                agentsave.accept(
                    self.parent,
                    self.child,
                    bad,
                    expected=self.pin,
                    approved=hashlib.sha256(bad).hexdigest(),
                )
            self.assertFalse(self.child.exists())

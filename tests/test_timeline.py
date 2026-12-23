import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import agentsave as api
from agentsave import Timeline


def event(value, day=1, **changes):
    row = {
        "at": f"2040-03-{day:02}T12:00:00Z",
        "topic": "fault",
        "source": "log",
        "value": value,
        "reason": "Recorded at station 7",
    }
    return {**row, **changes}


def start():
    return {
        "identity": "Analyst",
        "working": "early",
        "tasks": ["check"],
        "events": [event("L")],
    }


class TimelineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "lab.atime"
        self.t = Timeline.create(self.path, start())

    def test_rollback_detaches_even_at_tip_and_preserves_return(self):
        t = self.t.snapshot("early")
        a = t.record({"working": "done", "tasks": [], "events": [event("D", 2)]})
        original = a.restore(full=True)
        self.assertEqual(original["parent"], t.status()["id"])
        old = a.rollback("early")
        self.assertEqual(old.restore(full=True), t.restore(full=True))
        self.assertIsNone(old.status()["branch"])
        with self.assertRaisesRegex(ValueError, "branch"):
            old.record({"working": "bad"})
        b = old.branch("alternative").record({"events": [event("L", 2)]})
        self.assertEqual(b.restore()["tasks"], ["check"])
        back = Timeline.open(self.path, expected=b.revision).switch("main")
        self.assertEqual(back.restore(full=True), original)
        self.assertEqual(
            back.switch("alternative").restore(full=True), b.restore(full=True)
        )
        self.assertEqual(b.restore("@1"), t.restore())

    def test_incremental_storage_and_exact_compatible_exports(self):
        seed = self.root / "seed.asav"
        child = self.root / "child.asav"
        pin = api.save(seed, start())
        delta = {"working": "after", "events": [event("D", 1)]}
        other = api.fork(seed, child, delta, expected=pin)
        with self.assertRaises(ValueError):
            Timeline.import_save(self.root / "bad", child, expected=pin)
        t = Timeline.import_save(self.root / "new.atime", child, expected=other)
        for db in [t, self.t.record(delta)]:
            self.assertEqual(db.status()["id"], other)
            self.assertEqual(db.restore(full=True), api.restore(child, full=True))
        out = self.root / "out.asav"
        t.export(out)
        self.assertEqual(out.read_bytes(), child.read_bytes())
        for i in range(10):
            t = t.record({"working": str(i)})
        self.assertEqual(t.path.read_bytes().count(b"Recorded at station 7"), 2)
        self.assertEqual(t.status()["node"], "@11")
        with self.assertRaises(FileExistsError):
            t.export(out)

    def test_bad_input_or_name_never_changes_file(self):
        t = self.t.snapshot("label")
        old = self.path.read_bytes()
        for name in ["label", "main", "../go", "", "@1", "Z" * 41, False, "A\n"]:
            for fn in [t.snapshot, t.branch]:
                with self.assertRaises(ValueError):
                    fn(name)
        for update in [
            {"identity": "other"},
            {"events": [event("v", at="2000-01-01T00:00:00Z")]},
            {"tasks": "bad"},
            {"events": [event("v", source="inherited:made-up")]},
        ]:
            with self.assertRaises(ValueError):
                t.record(update)
        with self.assertRaises(ValueError):
            t.switch("label")
        with self.assertRaises(ValueError):
            t.rollback("@2")
        with self.assertRaises(ValueError):
            t.restore("unknown")
        with self.assertRaises(FileExistsError):
            Timeline.create(self.path, start())
        self.assertEqual(self.path.read_bytes(), old)

    def test_stale_cursor_after_round_trip_and_swapped_file(self):
        t = self.t.branch("different").switch("main")
        self.assertEqual(t.restore(), self.t.restore())
        with self.assertRaisesRegex(ValueError, "revision"):
            self.t.record({"working": "late"})
        with self.assertRaises(ValueError):
            Timeline.open(self.path, expected=self.t.revision)
        with self.assertRaises(ValueError):
            t.restore(expected="0" * 64)
        other = Timeline.create(
            self.root / "other.atime", dict(start(), identity="other")
        )
        os.replace(other.path, self.path)
        with self.assertRaises(ValueError):
            t.switch("different")
        self.assertEqual(Timeline.open(self.path).revision, other.revision)

    def test_two_writers_one_wins(self):
        def race(i):
            try:
                return self.t.record({"working": str(i)}).revision
            except ValueError as e:
                self.assertIn("revision", str(e))
                return None

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(race, range(2)))
        self.assertEqual([r for r in results if r], [Timeline.open(self.path).revision])

    def test_failure_boundaries_and_symlinks(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        raw = self.path.read_bytes()
        for name in ["os.fsync", "os.replace"]:
            with patch(name, side_effect=OSError), self.assertRaises(OSError):
                self.t.record({})
            self.assertEqual(self.path.read_bytes(), raw)
        link = self.root / "link"
        link.symlink_to(self.path)
        with self.assertRaises(OSError):
            Timeline.open(link)
        with patch("os.fsync", side_effect=[None, OSError]), self.assertRaises(OSError):
            self.t.record({})
        self.assertEqual(Timeline.open(self.path).restore("@1"), self.t.restore())
        with self.assertRaises(ValueError):
            self.t.record({})

    def test_corrupt_inactive_history_blocks_restart(self):
        self.t.record({"working": "elsewhere"}).branch("sibling", "@1")
        raw = self.path.read_bytes()
        for broken in [
            raw[:-1],
            raw + b"\n",
            raw.replace(b"elsewhere", b"ELSEWHERE"),
            b"{}",
        ]:
            self.path.write_bytes(broken)
            with self.assertRaises(ValueError):
                Timeline.open(self.path)

    def test_exact_backup_rejects_valid_substitute_even_if_answers_agree(self):
        t = self.t.branch("other").record({"working": "here"}).switch("main")
        backup = self.root / "archive"
        dest = self.root / "restored.atime"
        t.backup(backup)
        self.assertNotEqual(backup.stat().st_ino, self.path.stat().st_ino)
        with self.assertRaises(FileExistsError):
            t.backup(backup)
        with self.assertRaises(ValueError):
            Timeline.open(backup)
        other = Timeline.create(
            self.root / "other", dict(start(), events=[event("L", reason="wrong")])
        )
        self.assertEqual(other.restore()["summary"], t.restore()["summary"])
        bad = self.root / "wrong"
        other.backup(bad)
        original = self.path.read_bytes()
        self.path.write_bytes(original[:-18])
        for data in [
            bad.read_bytes(),
            backup.read_bytes()[:-3],
            backup.read_bytes() + b"suffix",
        ]:
            bad.write_bytes(data)
            with self.assertRaises(ValueError):
                Timeline.recover(bad, dest, expected=t.revision)
            self.assertFalse(dest.exists())
        with self.assertRaises(FileExistsError):
            Timeline.recover(backup, self.path, expected=t.revision)
        restored = Timeline.recover(backup, dest, expected=t.revision)
        self.assertEqual(dest.read_bytes(), original)
        self.assertEqual(
            restored.restore("other", full=True), t.restore("other", full=True)
        )
        self.assertEqual(self.path.read_bytes(), original[:-18])

    def test_inherited_evidence_stays_attributed_at_receiver_boundary(self):
        import hashlib
        import json

        t = self.divergent()
        args = ("copy", "sibling", [2], event("L", 5)["at"])
        m = t.merge(*args, approved=hashlib.sha256(t.preview(*args)).hexdigest())
        pin = m.status()["id"]
        for opts in ({}, {"with_context": True}):
            with self.assertRaisesRegex(ValueError, "evidence"):
                m.handoff("fault", expected=pin, **opts)
        item = json.loads(m.handoff("fault", evidence=True, expected=pin).payload)[
            "evidence"
        ]
        self.assertEqual(item["source"], f"inherited:{t.restore('sibling')['id']}:2")
        self.assertEqual(json.loads(item["reason"]), event("L", 2))
        direct = m.record({"events": [event("D", 6)]})
        self.assertEqual(
            json.loads(direct.handoff("fault", expected=direct.status()["id"]).payload)[
                "value"
            ],
            "D",
        )
        with self.assertRaises(ValueError):
            direct.switch("main").preview("roundtrip", "copy", [4], event("L", 7)["at"])

    def test_exact_recovery_of_a_missing_decisive_row(self):
        t = self.divergent()
        archive = self.root / "good"
        t.backup(archive)
        other = (
            Timeline.create(self.root / "another.atime", start())
            .record(
                {"events": [event("D", 2, reason="Different basis"), event("L", 3)]}
            )
            .branch("sibling", "@1")
            .record({"events": [event("L", 2), event("L", 3)]})
            .switch("main")
        )
        wrong = self.root / "wrong"
        other.backup(wrong)
        self.assertEqual(t.restore()["summary"], other.restore()["summary"])
        self.assertEqual(
            t.restore(full=True)["events"][1]["value"],
            other.restore(full=True)["events"][1]["value"],
        )
        original = self.path.read_bytes()
        import json

        row = (
            json.dumps(event("D", 2), sort_keys=True, separators=(",", ":")).encode()
            + b","
        )
        self.assertEqual(original.count(row), 1)
        self.path.write_bytes(original.replace(row, b""))
        with self.assertRaises(ValueError):
            Timeline.open(self.path)
        out = self.root / "repaired"
        with self.assertRaisesRegex(ValueError, "revision"):
            Timeline.recover(wrong, out, expected=t.revision)
        self.assertFalse(out.exists())
        recovered = Timeline.recover(archive, out, expected=t.revision)
        self.assertEqual(out.read_bytes(), original)
        self.assertEqual(recovered.restore(full=True)["events"][1], event("D", 2))

    def test_semantic_replay_and_limits_even_with_consistent_checksum(self):
        import hashlib
        import json

        root = {"parent": None, "state": start()}

        def journal(steps):
            payload = (
                json.dumps(steps, sort_keys=True, separators=(",", ":")).encode()
                + b"\n"
            )
            magic = b"AgentTimeline/1 "
            self.path.write_bytes(
                magic
                + hashlib.sha256(magic + payload).hexdigest().encode()
                + b"\n"
                + payload
            )

        for steps in [
            [root, None],
            [root, {"op": "switch", "name": "ghost"}],
            [
                root,
                {
                    "op": "merge",
                    "donor": "@1",
                    "rows": [1],
                    "name": "branch",
                    "at": event("D", 3)["at"],
                },
            ],
            [root] + [{"op": "switch", "name": "main"}] * 1024,
            [root] + [{"op": "record", "update": {}}] * 256,
        ]:
            journal(steps)
            with self.assertRaises(ValueError):
                Timeline.open(self.path)
        journal([root])
        self.assertEqual(Timeline.open(self.path).revision, self.t.revision)
        with (
            patch("agentsave._graph.MAX_REPLAY", 1),
            self.assertRaisesRegex(ValueError, "budget"),
        ):
            Timeline.open(self.path)

    def divergent(self):
        a = self.t.record({"events": [event("D", 2), event("L", 3)]})
        return (
            a.branch("sibling", "@1")
            .record({"events": [event("L", 2), event("L", 3)]})
            .switch("main")
        )

    def test_differences_are_not_just_latest_summaries(self):
        t = self.divergent()
        d = t.diff("main", "sibling")
        self.assertEqual(d["common"], "@1")
        self.assertEqual(d["context"], {})
        self.assertEqual(
            d["events"], [{"row": 2, "left": event("D", 2), "right": event("L", 2)}]
        )
        self.assertEqual(t.diff("@1", "@2")["events"][0]["left"], None)
        self.assertEqual(t.diff("main", "main")["events"], [])
        after = t.record({"tasks": [], "working": "later"})
        self.assertEqual(
            after.diff("@2", "main")["context"]["tasks"],
            {"left": ["check"], "right": []},
        )
        after.restore(full=True)["events"][0]["value"] = "mutated"
        d["events"][0]["left"]["value"] = "also mutated"
        self.assertEqual(
            after.restore(full=True)["events"][:2], [event("L"), event("D", 2)]
        )

    def test_branch_isolation_in_receiver_packet_and_reviewed_write(self):
        import hashlib
        import json

        t = self.divergent()
        pin = t.status()["id"]
        other = t.switch("sibling")

        def packet(x, **opts):
            return x.handoff("fault", expected=x.status()["id"], **opts).payload

        self.assertEqual(packet(t, with_context=True), packet(other, with_context=True))
        for x, v in [(t, "D"), (other, "L")]:
            wire = packet(x, as_of=event("L", 2)["at"])
            self.assertEqual(json.loads(wire)["evidence"], event(v, 2))
            self.assertNotIn(b"sibling", wire)
        with self.assertRaises(ValueError):
            other.handoff("fault", expected=pin)
        reply = api.propose(
            b'{"value":"D","reason":"why"}',
            expected=pin,
            topic="fault",
            at=event("D", 4)["at"],
        )
        approved = hashlib.sha256(reply).hexdigest()
        with self.assertRaises(ValueError):
            other.accept(reply, approved=approved)
        back = other.switch("main")
        with self.assertRaises(ValueError):
            back.accept(reply + b" ", approved=approved)
        child = back.accept(reply, approved=approved)
        self.assertEqual(
            child.restore(full=True)["events"][-1]["source"], "receiver-proposal"
        )
        self.assertEqual(child.restore("sibling"), other.restore())

    def test_approved_inheritance_binds_both_nodes_and_revision(self):
        import hashlib
        import json

        t = self.divergent().switch("sibling")
        original = self.path.read_bytes()
        args = ("blend", "main", [2], event("L", 5)["at"])
        draft = t.preview(*args)
        approval = hashlib.sha256(draft).hexdigest()
        self.assertEqual(json.loads(draft)["originals"], [event("D", 2)])
        self.assertEqual(json.loads(draft)["replaces"], {"fault": "L"})
        for change in [
            ("second", *args[1:]),
            ("blend", "main", [3], args[3]),
            (*args[:3], event("L", 6)["at"]),
        ]:
            with self.assertRaises(ValueError):
                t.merge(*change, approved=approval)
        self.assertEqual(self.path.read_bytes(), original)
        m = t.merge(*args, approved=approval)
        child = Timeline.open(self.path, expected=m.revision).restore(full=True)
        self.assertEqual(child["events"][:-1], t.restore(full=True)["events"])
        self.assertEqual(child["parent"], t.status()["id"])
        self.assertEqual(child["summary"], {"fault": "D"})
        self.assertEqual(
            child["events"][-1]["source"], f"inherited:{t.restore('main')['id']}:2"
        )
        self.assertEqual(child["events"][-1]["at"], args[3])
        self.assertIn("station 7", child["events"][-1]["reason"])
        self.assertEqual(m.status()["branch"], "blend")
        for branch in ["main", "sibling"]:
            self.assertEqual(m.restore(branch, full=True), t.restore(branch, full=True))
        self.assertEqual(m.diff("blend", "main")["common"], "@1")
        self.assertEqual(m.diff("blend", "sibling")["common"], "@3")

    def test_refuse_implicit_or_ambiguous_imports(self):
        import hashlib

        t = self.divergent()
        at = event("L", 4)["at"]
        for rows in [[], [1], [2, 2], [3, 2], [4], [True], [-1], [2.0]]:
            with self.assertRaises(ValueError):
                t.preview("copy", "sibling", rows, at)
        with self.assertRaises(ValueError):
            t.preview("copy", "sibling", [2], event("D")["at"])
        args = ("copy", "sibling", [2, 3], at)
        digest = hashlib.sha256(t.preview(*args)).hexdigest()
        later = t.switch("sibling").switch("main")
        with self.assertRaises(ValueError):
            later.merge(*args, approved=digest)
        with self.assertRaises(ValueError):
            t.merge(*args, approved=digest)
        self.assertEqual(
            len(
                later.merge(
                    *args, approved=hashlib.sha256(later.preview(*args)).hexdigest()
                ).restore(full=True)["events"]
            ),
            5,
        )

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agentsave as api


def observation(
    day, topic="route", value="bridge", source="field", reason="Inspection"
):
    return {
        "topic": topic,
        "at": f"2040-06-{day:02}T08:00:00Z",
        "value": value,
        "source": source,
        "reason": reason,
    }


class StoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "noon.asav"
        self.state = {
            "identity": "Scout",
            "working": "Checking route",
            "tasks": ["Get map"],
            "events": [
                observation(1, value="ferry"),
                observation(2, "sky", "blue"),
                observation(3, source="forecast"),
                observation(4, "tide", "high"),
            ],
        }
        self.pin = api.save(self.path, self.state)

    def test_missing_unused_record_separates_query_and_verification(self):
        self.assertEqual(
            api.verify(self.path),
            {"id": self.pin, "event_count": 4, "archive": "complete"},
        )
        self.path.write_bytes(self.path.read_bytes().rsplit(b"\n", 2)[0] + b"\n")
        result = api.recall(self.path, "route", source="field", expected=self.pin)
        self.assertEqual(
            (result["value"], result["rows_read"], result["archive"]),
            ("ferry", 2, "not_checked"),
        )
        for func in (api.verify, api.restore):
            with (
                self.subTest(func=func),
                self.assertRaisesRegex(ValueError, "evidence"),
            ):
                func(self.path)
        with self.assertRaisesRegex(ValueError, "evidence"):
            api.recall(self.path, "tide", source="field")

    def test_identical_working_state_different_revised_decision(self):
        twin = self.root / "twin.asav"
        events = [observation(1, value="train"), *self.state["events"][1:]]
        other = api.save(twin, dict(self.state, events=events))
        a, b = api.restore(self.path), api.restore(twin)
        self.assertNotEqual(a.pop("id"), b.pop("id"))
        self.assertEqual(a, b)
        self.assertEqual(
            api.recall(self.path, "route", source="field")["value"], "ferry"
        )
        self.assertEqual(api.recall(twin, "route", source="field")["value"], "train")
        for func in (
            api.restore,
            api.verify,
            lambda p, **kw: api.recall(p, "route", **kw),
        ):
            with (
                self.subTest(func=func),
                self.assertRaisesRegex(ValueError, "expected"),
            ):
                func(self.path, expected=other)

    def test_independent_forks(self):
        original = self.path.read_bytes()
        first, second = self.root / "a.asav", self.root / "b.asav"
        left = api.fork(
            self.path, first, {"tasks": [], "events": [observation(5, value="detour")]}
        )
        right = api.fork(
            self.path,
            second,
            {"working": "Waiting", "events": [observation(5, value="rail")]},
        )
        self.assertNotEqual(left, right)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(api.recall(self.path, "route")["value"], "bridge")
        self.path.unlink()
        a = api.restore(first, expected=left, full=True)
        b = api.restore(second, expected=right, full=True)
        for item in (a, b):
            self.assertEqual(item["events"][:-1], self.state["events"])
            self.assertEqual(item["parent"], self.pin)
        self.assertEqual(
            (a["summary"]["route"], b["summary"]["route"]), ("detour", "rail")
        )
        self.assertEqual((a["tasks"], b["tasks"]), ([], ["Get map"]))
        self.assertEqual((a["working"], b["working"]), ("Checking route", "Waiting"))

    def test_fork_rejects_replacement_or_missing_parent_data(self):
        dest = self.root / "child.asav"
        with self.assertRaises(ValueError):
            api.fork(self.path, dest, {"identity": "new"})
        with self.assertRaises(ValueError):
            api.fork(self.path, dest, {}, expected="0" * 64)
        self.path.write_bytes(self.path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            api.fork(self.path, dest, {})
        self.assertFalse(dest.exists())

    def test_bad_input_is_never_published(self):
        cases = [
            dict(self.state, extra="not supported"),
            dict(self.state, identity=" "),
            dict(self.state, working=[]),
            dict(self.state, tasks=[True]),
            dict(self.state, events={}),
            dict(self.state, events=[{}]),
            dict(self.state, events=[observation(31)]),
            dict(self.state, events=[observation(3), observation(2)]),
            dict(self.state, events=[observation(1, source="")]),
            dict(self.state, events=[dict(observation(1), value=None)]),
            dict(self.state, events=[observation(1, reason="x" * 66000)]),
        ]
        for i, state in enumerate(cases):
            with self.subTest(case=i):
                dest = self.root / f"bad-{i}.asav"
                with self.assertRaises(ValueError):
                    api.save(dest, state)
                self.assertFalse(dest.exists())

    def test_invalid_query_does_not_mean_absence(self):
        for query in (
            {"as_of": "tomorrow"},
            {"source": ""},
            {"as_of": "2040-06-31T08:00:00Z"},
        ):
            with self.subTest(query=query), self.assertRaises(ValueError):
                api.recall(
                    self.path,
                    "route",
                    source=query.get("source"),
                    as_of=query.get("as_of"),
                )

    def test_unordered_fork_refused(self):
        with self.assertRaises(ValueError):
            api.fork(self.path, self.root / "older.asav", {"events": [observation(1)]})

    def test_malformed_manifest_rejected_even_with_new_checksum(self):
        _, manifest, body = self.path.read_bytes().split(b"\n", 2)
        proper = json.loads(manifest)
        bad_entry = list(proper["index"][0])
        bad_entry[2] = -1
        for header in (
            [],
            dict(proper, parent="bad"),
            dict(proper, index=[bad_entry]),
            dict(proper, index=list(reversed(proper["index"]))),
            dict(proper, index=[[0]]),
            dict(proper, summary={}),
            dict(proper, extra=True),
        ):
            raw = (
                json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
                + b"\n"
            )
            tag = (
                b"AgentSave/1 "
                + hashlib.sha256(b"AgentSave/1 " + raw).hexdigest().encode()
            )
            self.path.write_bytes(tag + b"\n" + raw + body)
            with self.subTest(header=type(header)), self.assertRaises(ValueError):
                api.recall(self.path, "route")

    def test_validly_framed_invalid_event_cannot_enter_history(self):
        _, manifest, row, other = self.path.read_bytes().split(b"\n", 3)
        bad = row.replace(b'"field"', b'"     "') + b"\n"
        new = (
            manifest.replace(
                hashlib.sha256(row + b"\n").hexdigest().encode(),
                hashlib.sha256(bad).hexdigest().encode(),
            )
            + b"\n"
        )
        tag = (
            b"AgentSave/1 " + hashlib.sha256(b"AgentSave/1 " + new).hexdigest().encode()
        )
        self.path.write_bytes(tag + b"\n" + new + bad + other)
        with self.assertRaises(ValueError):
            api.restore(self.path)
        with self.assertRaises(ValueError):
            api.recall(self.path, "route", source="field")

    def test_damage_blocks_affected_reads(self):
        raw = self.path.read_bytes()
        tag, manifest, body = raw.split(b"\n", 2)
        for damaged in [
            raw.replace(b"AgentSave/1", b"AgentSave/2"),
            raw + b"extra",
            raw.replace(b"Scout", b"Scoot"),
            raw[:20],
            b"",
            raw[:-5],
        ]:
            self.path.write_bytes(damaged)
            with self.subTest(size=len(damaged)), self.assertRaises(ValueError):
                api.verify(self.path)
        self.path.write_bytes(
            tag + b"\n" + manifest + b"\n" + body.replace(b"ferry", b"truck")
        )
        with self.assertRaisesRegex(ValueError, "evidence"):
            api.recall(self.path, "route", source="field")
        self.assertEqual(api.recall(self.path, "route")["archive"], "not_checked")
        with self.assertRaisesRegex(ValueError, "evidence"):
            api.verify(self.path)

    def test_private_even_with_permissive_umask(self):
        old = os.umask(0)
        try:
            dest = self.root / "mode.asav"
            api.save(dest, self.state)
            self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        finally:
            os.umask(old)

    def test_failure_before_publication_leaves_no_partial_save(self):
        with (
            patch("os.fsync", side_effect=OSError("device fault")),
            self.assertRaises(OSError),
        ):
            api.fork(self.path, self.root / "child.asav", {})
        self.assertEqual(list(self.root.iterdir()), [self.path])
        api.verify(self.path, expected=self.pin)

    def test_no_clobber_even_at_publication(self):
        dest = self.root / "raced.asav"
        real_link = os.link

        def competing_writer(src, target):
            dest.write_bytes(b"winner")
            return real_link(src, target)

        with patch("os.link", competing_writer), self.assertRaises(FileExistsError):
            api.save(dest, self.state)
        self.assertEqual(dest.read_bytes(), b"winner")
        self.assertEqual(set(self.root.iterdir()), {self.path, dest})

    def test_symlink_is_not_a_checkpoint(self):
        link = self.root / "link.asav"
        link.symlink_to(self.path)
        with self.assertRaises(OSError):
            api.restore(link)
        with self.assertRaises(FileExistsError):
            api.save(link, self.state)
        self.assertEqual(api.verify(self.path)["id"], self.pin)

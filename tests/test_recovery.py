import tempfile
import unittest
from pathlib import Path
from shutil import copyfile

from agentsave import Segments, recall, store, verify
from agentsave.recovery import authorize, recover, repair


def row(day, decision, source):
    return {
        "at": f"2041-01-{day:02}T00:00:00Z",
        "topic": "trust",
        "value": decision,
        "source": source,
        "reason": "journal",
    }


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.root = self.d / "a.aseg"
        self.auth = self.d / "pin.authority"
        self.out = self.d / "out.asav"
        self.old = self.d / "old.asav"
        self.now = self.d / "now.asav"
        self.original = row(5, "yes", "help")
        self.correction = row(8, "no", "correction:1")
        self.start = Segments.create(
            self.root,
            {
                "identity": "a",
                "working": "then",
                "tasks": [],
                "events": [self.original],
            },
        )
        self.start.export(self.old)
        self.end = self.start.record(
            {"events": [self.correction], "working": "now", "tasks": ["check"]}
        )
        self.end.export(self.now)
        self.sources = {self.old: self.start.revision, self.now: self.end.revision}
        self.pin = authorize(
            self.root,
            "main",
            self.auth,
            expected=self.end.revision,
            sources=self.sources,
        )

    def hole(self, event):
        return self.root / (store._digest(store._line(event)) + ".row")

    def fix(self, source=None):
        return repair(self.auth, source or self.old, self.out, expected=self.pin)

    def test_restore_original_and_keep_correction(self):
        gap = self.hole(self.original)
        gap.unlink()
        r = self.fix()
        self.assertEqual(r["rows"], [1])
        self.assertEqual(r["corrections"], [[1, 2]])
        self.assertEqual(self.out.read_bytes(), self.now.read_bytes())
        self.assertFalse(gap.exists())
        self.assertEqual(
            recall(self.out, "trust", as_of=self.original["at"])["value"], "yes"
        )
        self.assertEqual(recall(self.out, "trust")["value"], "no")
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            self.fix()

    def test_old_donor_cannot_undo_correction_even_with_other_gap(self):
        for event in (self.correction, self.original):
            self.hole(event).unlink()
            with self.assertRaises(ValueError):
                self.fix()
            self.assertFalse(self.out.exists())
        self.assertEqual(self.fix(self.now)["rows"], [1, 2])
        self.assertEqual(self.out.read_bytes(), self.now.read_bytes())

    def test_current_independent_when_entire_store_missing(self):
        self.root.rename(self.d / "lost")
        with self.assertRaises(ValueError):
            recover(self.auth, self.old, self.out, expected=self.pin)
        self.assertFalse(self.out.exists())
        recover(self.auth, self.now, self.out, expected=self.pin)
        self.assertEqual(self.out.read_bytes(), self.now.read_bytes())

    def test_path_identity_content_and_authority(self):
        gap = self.hole(self.original)
        gap.write_bytes(b"wrong")
        other = self.d / "same"
        copyfile(self.old, other)
        with self.assertRaises(ValueError):
            self.fix(other)
        renamed = self.old.rename(self.d / "renamed")
        other.rename(self.old)
        with self.assertRaises(ValueError):
            self.fix()
        renamed.replace(self.old)
        self.old.write_bytes(self.now.read_bytes())
        with self.assertRaises(ValueError):
            self.fix()
        self.auth.write_bytes(self.auth.read_bytes().replace(b'"main"', b'"side"'))
        with self.assertRaisesRegex(ValueError, "authority"):
            self.fix()
        self.assertFalse(self.out.exists())

    def test_old_authority_and_backup_together(self):
        older = self.d / "obsolete"
        branch = self.start.branch("old")
        oldpin = authorize(
            self.root,
            "old",
            older,
            expected=branch.revision,
            sources={self.old: branch.revision},
        )
        self.assertNotEqual(oldpin, self.pin)
        with self.assertRaises(ValueError):
            recover(older, self.old, self.out, expected=self.pin)
        self.assertFalse(self.out.exists())
        verify(self.old, expected=self.start.checkpoint)

    def test_incompatible_donor_same_answer(self):
        side = self.start.branch("side").record(
            {"events": [dict(self.correction, reason="different")]}
        )
        alt = self.d / "side"
        side.export(alt)
        for rev in (side.revision, self.end.revision):
            with self.assertRaises(ValueError):
                authorize(
                    self.root,
                    "main",
                    self.d / "no",
                    expected=self.end.revision,
                    sources={alt: rev},
                )
        self.assertFalse((self.d / "no").exists())

    def test_stale_head_and_in_store_policy(self):
        with self.assertRaises(ValueError):
            authorize(
                self.root,
                "main",
                self.root / "bad",
                expected=self.end.revision,
                sources=self.sources,
            )
        self.end.record({"working": "later"})
        self.hole(self.original).unlink()
        with self.assertRaises(ValueError):
            self.fix()
        self.assertFalse(self.out.exists())

    def test_shared_copy_without_matching_enrollment(self):
        import os

        os.link(self.old, self.d / "hardlink")
        self.hole(self.original).unlink()
        with self.assertRaises(ValueError):
            self.fix()
        self.assertFalse(self.out.exists())

    def test_corrupt_original_and_damaged_authority(self):
        gap = self.hole(self.original)
        gap.write_bytes(store._line(dict(self.original, reason="invented")))
        with self.assertRaises(ValueError):
            repair(self.auth, self.old, self.out, expected="0" * 64)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.fix()["rows"], [1])
        self.assertEqual(self.out.read_bytes(), self.now.read_bytes())
        self.assertNotEqual(gap.read_bytes(), store._line(self.original))

    def test_invalid_correction_reference(self):
        bad = self.end.record({"events": [row(9, "why", "correction:3")]})
        with self.assertRaises(ValueError):
            authorize(
                self.root,
                "main",
                self.d / "bad",
                expected=bad.revision,
                sources=self.sources,
            )

    def test_missing_metadata_intact_and_symlink(self):
        with self.assertRaises(ValueError):
            self.fix()
        node = self.root / (self.start.revision + ".node")
        node.write_bytes(b"broken")
        with self.assertRaises(ValueError):
            self.fix()
        self.assertFalse(self.out.exists())
        self.old.unlink()
        self.old.symlink_to(self.now)
        with self.assertRaises(ValueError):
            self.fix()

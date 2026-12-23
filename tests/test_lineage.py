import json
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, pages, schema, store


def event(value, source="field", topic="route"):
    return {
        "at": "2042-03-03T12:00:00Z",
        "topic": topic,
        "source": source,
        "reason": "Déjà vu\n風",
        "value": value,
    }


class History(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d = Path(temp.name)
        self.root, self.index = self.d / "site.aseg", self.d / "site.alink"
        self.original = [event("D"), event("D"), event("L", "correction:1")]
        self.first = self.create(self.original)
        self.tip = self.first.record({"working": "new"}).record(
            {"events": [event("D", "correction:3"), event("F")]}
        )
        self.events = self.original + [event("D", "correction:3"), event("F")]
        pages.pack(self.root, "main", expected=self.tip.revision)

    def create(self, events):
        return Segments.create(
            self.root, {"identity": "lab", "working": "", "tasks": [], "events": events}
        )

    def build(self):
        from agentsave import lineage

        self.pin = lineage.build(
            self.root, "main", self.index, expected=self.tip.revision
        )

    def trace(self, row, **overrides):
        from agentsave import lineage

        options = {"expected": self.tip.revision, "index_pin": self.pin}
        return lineage.trace(
            self.root, "main", self.index, row=row, **(options | overrides)
        )

    def check(self, rows):
        for row in rows:
            self.assertEqual(
                self.trace(row),
                {
                    "archive": "not_checked",
                    "branch": "main",
                    "revision": self.tip.revision,
                    "origin": rows[0],
                    "latest": rows[-1],
                    "history": [{"row": k, "event": self.events[k - 1]} for k in rows],
                },
            )

    def test_equal_value_is_not_equal_history(self):
        self.build()
        self.check([1, 3, 4])
        self.check([2])  # byte-identical to row 1
        self.check([5])  # latest on topic, not latest linked version

    def test_repeated_edits_of_the_same_original_and_of_an_older_edit(self):
        more = [event("A", "correction:1"), event("B", "correction:3")]
        self.events += more
        self.tip = self.tip.record({"events": more})
        pages.pack(self.root, "main", expected=self.tip.revision)
        self.build()
        self.check([1, 3, 4, 6, 7])

    def test_bind_head_branch_and_independent_index_pin(self):
        from agentsave import lineage

        self.tip.branch("same")
        self.build()
        with self.assertRaisesRegex(ValueError, "wrong index scope"):
            lineage.trace(
                self.root,
                "same",
                self.index,
                row=1,
                expected=self.tip.revision,
                index_pin=self.pin,
            )
        with self.assertRaisesRegex(ValueError, "wrong index pin"):
            self.trace(1, index_pin="0" * 64)
        later = self.tip.record({"working": "next"})
        with self.assertRaisesRegex(ValueError, "stale head"):
            self.trace(1)
        with self.assertRaisesRegex(ValueError, "wrong index scope"):
            self.trace(1, expected=later.revision)
        with self.assertRaisesRegex(ValueError, "stale head"):
            self.build()

    def test_row_bounds_and_empty_history(self):
        self.build()
        for row in [True, 1.0, None, "1", -1, 0, 6]:
            with (
                self.subTest(row=row),
                self.assertRaisesRegex(ValueError, "row unavailable"),
            ):
                self.trace(row)
        self.root, self.index = self.d / "empty", self.d / "empty.alink"
        self.tip = self.create([])
        pages.pack(self.root, "main", expected=self.tip.revision)
        self.build()
        with self.assertRaisesRegex(ValueError, "row unavailable"):
            self.trace(1)

    def test_invalid_links_prevent_publication_even_outside_family(self):
        for i, bad in enumerate(
            [
                event("L", "correction:02"),
                event("L", "correction:6"),
                event("L", "correction:1", "weather"),
            ]
        ):
            self.root = self.d / str(i)
            self.tip = self.create(self.events + [bad])
            pages.pack(self.root, "main", expected=self.tip.revision)
            with self.assertRaisesRegex(ValueError, "invalid correction link"):
                self.build()
            self.assertFalse(self.index.exists())

    def test_no_clobber_no_symlink_and_private_index(self):
        self.build()
        self.assertEqual(self.index.stat().st_mode & 0o077, 0)
        saved = self.index.read_bytes()
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertEqual(self.index.read_bytes(), saved)
        alias = self.d / "alias"
        alias.symlink_to(self.index)
        self.index = alias
        with self.assertRaisesRegex(ValueError, "direct path"):
            self.trace(1)

    def test_changed_link_directory_cannot_hide_reversal(self):
        self.build()
        data = json.loads(self.index.read_bytes())
        data["links"].pop()
        self.index.write_bytes(store._line(data))
        with self.assertRaisesRegex(ValueError, "wrong index pin"):
            self.trace(1)
        self.index.write_bytes(b" " * (schema.MAX_HEADER + 1))
        with self.assertRaisesRegex(ValueError, "oversize segment"):
            self.trace(1)

    def test_recompressed_correct_answer_wrong_evidence_is_refused(self):
        self.build()
        page = self.root / (self.tip.revision + ".apage")
        decoded = zlib.decompress(page.read_bytes()[len(pages.MAGIC) :])
        for bad in [
            decoded.replace(b"field", b"other"),
            decoded + b"{}\n",
            decoded[:-1],
        ]:
            self.assertNotEqual(bad, decoded)
            page.write_bytes(pages.MAGIC + zlib.compress(bad))
            with self.assertRaises(ValueError):
                self.trace(1)
        self.assertEqual(Segments.open(self.root, "main").restore(), self.tip.restore())

    def test_missing_tail_is_not_full_restore(self):
        for k in range(pages.WIDTH):
            self.tip = self.tip.record({"events": [event(str(k))]})
        pages.pack(self.root, "main", expected=self.tip.revision)
        self.build()
        tail = self.root / (self.tip.revision + ".apage")
        tail.unlink()
        self.check([1, 3, 4])
        with self.assertRaises(FileNotFoundError):
            self.trace(5 + pages.WIDTH)
        with self.assertRaises(FileNotFoundError):
            pages.open_packed(self.root, "main", expected=self.tip.revision)
        self.index = self.d / "absent.alink"
        with self.assertRaises(FileNotFoundError):
            self.build()
        self.assertFalse(self.index.exists())

    def test_one_page_read_each_and_no_loose_dependency(self):
        for k in range(30):
            self.tip = self.tip.record({"events": [event(str(k))]})
        self.tip = self.tip.record({"events": [event("L", "correction:4")]})
        pages.pack(self.root, "main", expected=self.tip.revision)
        for p in self.root.iterdir():
            if p.suffix in {".row", ".node"}:
                p.unlink()
        self.build()
        with patch.object(store, "_reader", wraps=store._reader) as reader:
            result = self.trace(3)
        opened = [c.args[0] for c in reader.call_args_list]
        self.assertEqual(
            sorted(x.suffix for x in opened), [".alink", ".apage", ".apage", ".head"]
        )
        self.assertEqual(len(set(opened)), len(opened))
        self.assertEqual([x["row"] for x in result["history"]], [1, 3, 4, 36])
        (self.root / (self.tip.revision + ".apage")).unlink()
        with self.assertRaises(FileNotFoundError):
            self.trace(1)

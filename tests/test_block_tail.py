import tempfile
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, lineage, pages, schema, segments, store
from experiments import block_tail as lab
from experiments.lineage_cost import fixture


class Blocks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.root = self.d / "test.aseg"
        self.a, self.b, self.c = fixture(True)[:3]
        self.state = {"identity": "lab", "working": "", "tasks": [], "events": [self.a]}
        self.rev, self.cp = lab._create(self.root, self.state)
        self.head = self.root / "main.head"

    def add(self, update):
        self.rev, self.cp = lab._record(self.root, update, expected=self.rev, width=4)
        return pages._page(self.root, self.rev)

    def view(self):
        return pages.open_packed(self.root, "main", expected=self.rev)

    def seal(self):
        self.add({"events": [self.b]})
        self.add({"working": "check"})
        return self.add({"events": [self.c]})

    def test_every_visible_prefix_and_explicit_family(self):
        ref = Segments.create(self.d / "reference", self.state)
        changes = [
            {"events": [self.b]},
            {},
            {"tasks": ["航"], "events": [self.c, self.a]},
            {"working": "港"},
            {"events": []},
            {},
            {"events": [dict(self.b, reason="sibling", source="correction:1")]},
            {},
        ]
        for i, change in enumerate(changes):
            ref = ref.record(change)
            self.add(change)
            self.assertEqual((self.rev, self.cp), (ref.revision, ref.checkpoint))
            view = self.view()
            self.assertEqual(view.restore(), ref.restore())
            ref.export(self.d / f"{i}.ref")
            view.export(self.d / f"{i}.asav")
            self.assertEqual(
                (self.d / f"{i}.ref").read_bytes(), (self.d / f"{i}.asav").read_bytes()
            )
        self.assertEqual({f.suffix for f in self.root.iterdir()}, {".head", ".apage"})
        file = self.d / "lab.alink"
        pin = lineage.build(self.root, "main", file, expected=self.rev)
        for n, ids in [(1, [1, 2, 3, 5]), (4, [4])]:
            q = lineage.trace(
                self.root, "main", file, expected=self.rev, index_pin=pin, row=n
            )
            self.assertEqual([k["row"] for k in q["history"]], ids)

    def test_corrupt_old_reason_and_missing_active_pages(self):
        sealed = self.seal()
        tail = self.add({"events": [dict(self.a, topic="other")]})
        before = self.head.read_bytes()
        for page in (sealed, tail):
            data = page.read_bytes()
            raw = pages._inflate(page, pages.LIMIT)
            changed = raw.replace(
                self.a["reason"].encode(), b"x" * len(self.a["reason"])
            )
            self.assertEqual(len(raw), len(changed))
            self.assertNotEqual(raw, changed)
            page.write_bytes(pages.MAGIC + zlib.compress(changed))
            with self.assertRaisesRegex(ValueError, "wrong page row"):
                self.add({})
            page.unlink()
            with self.assertRaises(FileNotFoundError):
                self.add({})
            with self.assertRaises(FileNotFoundError):
                self.view()
            self.assertEqual(before, self.head.read_bytes())
            page.write_bytes(data)
        self.assertEqual(self.view().restore()["events"][:3], [self.a, self.b, self.c])

    def test_obsolete_page_not_a_dependency_or_fallback(self):
        obsolete = pages._page(self.root, self.rev)
        sealed = self.seal()
        obsolete.unlink()
        self.add({})
        self.assertEqual(self.view().restore()["events"], [self.a, self.b, self.c])
        sealed.unlink()
        with self.assertRaises(FileNotFoundError):
            self.add({})

    def test_valid_content_wrong_grouping(self):
        sealed = self.seal()
        lines = pages._inflate(sealed, pages.LIMIT).splitlines(keepends=True)
        sealed.write_bytes(pages.MAGIC + zlib.compress(b"".join(lines[:2])))
        # The old singleton pages still give a valid logical history.
        self.assertEqual(self.view().restore()["events"], [self.a, self.b, self.c])
        with self.assertRaisesRegex(ValueError, "layout"):
            self.add({})
        self.assertEqual(self.head.read_bytes(), store._line(self.rev))

    def test_staging_checks_before_seal(self):
        self.add({})
        self.add({})
        publish = store._publish

        def change(path, chunks):
            publish(path, chunks)
            path.write_bytes(pages.MAGIC + zlib.compress(b"wrong\n"))

        with (
            patch.object(store, "_publish", change),
            self.assertRaisesRegex(ValueError, "page conflict"),
        ):
            self.add({"events": [self.b]})
        with self.assertRaisesRegex(ValueError, "page conflict"):
            self.add({"events": [self.b]})
        self.assertEqual(self.view().restore()["events"], [self.a])

    def test_no_clobber_and_stale_head(self):
        old = self.rev
        with (
            patch.object(segments, "_advance", side_effect=OSError("cut")),
            self.assertRaisesRegex(OSError, "cut"),
        ):
            self.add({})
        self.assertEqual(self.head.read_bytes(), store._line(old))
        staged = set(self.root.iterdir())
        self.add({})
        self.assertEqual(staged, set(self.root.iterdir()))
        with self.assertRaisesRegex(ValueError, "stale"):
            lab._record(self.root, {}, expected=old, width=4)
        self.assertEqual(self.head.read_bytes(), store._line(self.rev))

    def test_bounds_and_failed_sync(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        for bad in (True, 0, 17, 3.5):
            with self.assertRaisesRegex(ValueError, "width"):
                lab._record(self.root, {}, expected=self.rev, width=bad)
        for change in (
            {"identity": "changed"},
            {"tasks": [""]},
            {"events": [dict(self.a, source="inherited:x")]},
            {"events": [dict(self.a, at="2040-03-01T00:00:00Z")]},
        ):
            with self.assertRaises(ValueError):
                self.add(change)
        for obj, key, limit, reason in [
            (schema, "MAX_EVENTS", 1, "too many"),
            (segments, "MAX_NODES", 1, "snapshot"),
            (schema, "MAX_HEADER", 350, "manifest"),
            (schema, "MAX_BODY", 1100, "archive"),
        ]:
            with (
                patch.object(obj, key, limit),
                self.assertRaisesRegex(ValueError, reason),
            ):
                self.add({"events": [self.b]})
        with (
            patch("os.fsync", side_effect=OSError("sync")),
            self.assertRaisesRegex(OSError, "sync"),
        ):
            self.add({})
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_concurrent_rollover(self):
        self.add({})
        self.add({})

        def writer(item):
            try:
                return lab._record(
                    self.root, {"events": [item]}, expected=self.rev, width=4
                )
            except ValueError as exc:
                self.assertIn("stale", str(exc))

        with ThreadPoolExecutor(2) as pool:
            results = [x for x in pool.map(writer, [self.b, self.c]) if x]
        self.assertEqual(len(results), 1)
        self.rev, self.cp = results[0]
        self.assertEqual(self.view().checkpoint, self.cp)

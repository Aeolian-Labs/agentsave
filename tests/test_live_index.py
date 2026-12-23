import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, schema, segments, store
from experiments import live_index as lab
from experiments.lineage_cost import fixture


def files(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


class Individual(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.root = self.d / "lab.aseg"
        self.cache = self.d / "index.aseg"
        self.cache.mkdir(mode=0o700)
        self.a, self.b, self.c = fixture(True)[:3]
        self.state = {"identity": "港", "working": "", "tasks": [], "events": [self.a]}
        self.tip = Segments.create(self.root, self.state)
        self.rev = self.tip.revision
        self.pin = lab._build(self.root, self.cache, self.rev)
        self.head = self.root / "main.head"
        self.row = self.root / (store._digest(store._line(self.a)) + ".row")

    def step(self, change):
        return lab._step(self.root, self.cache, self.rev, self.pin, change)

    def test_every_publication_and_rebuild(self):
        ref = Segments.create(self.d / "ref", self.state)
        updates = [
            {"events": [self.b]},
            {"working": "風"},
            {},
            {"tasks": ["go"], "events": [self.c, self.a]},
            {"events": []},
            {"tasks": []},
            {"events": [dict(self.a, topic="other")]},
        ]
        for n, delta in enumerate(updates):
            self.rev, checkpoint, self.pin = self.step(delta)
            ref = ref.record(delta)
            self.assertEqual((self.rev, checkpoint), (ref.revision, ref.checkpoint))
            self.assertEqual(files(self.root), files(ref.root))
            actual = Segments.open(self.root, "main", expected=ref.revision)
            self.assertEqual(actual.restore(), ref.restore())
            self.cache = self.d / str(n)
            self.cache.mkdir()
            self.assertEqual(lab._build(self.root, self.cache, self.rev), self.pin)
            self.assertEqual(len(list(self.cache.glob("*.block"))), (n + 2).bit_count())

    def test_untrusted_files_and_pins(self):
        for path in list(self.cache.iterdir()):
            raw = path.read_bytes()
            for bad in (raw[:-1], b"z" + raw[1:], raw + b"x"):
                path.write_bytes(bad)
                with self.assertRaisesRegex(ValueError, "index"):
                    self.step({})
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                self.step({})
            path.write_bytes(raw)
        with self.assertRaises(FileNotFoundError):
            lab._step(self.root, self.cache, self.rev, "0" * 64, {})
        self.assertEqual(self.head.read_bytes(), store._line(self.rev))
        rev, _, _ = self.step({})
        with self.assertRaisesRegex(ValueError, "stale"):
            self.step({})
        with self.assertRaisesRegex(ValueError, "index"):
            lab._step(self.root, self.cache, rev, self.pin, {})
        self.assertEqual(self.head.read_bytes(), store._line(rev))

    def test_unrelated_and_shared_damage(self):
        side = self.tip.branch("side").record({"events": [self.c]})
        (self.root / (side.revision + ".node")).unlink()
        self.rev, _, self.pin = self.step({"events": [self.b]})
        before = self.head.read_bytes()
        for path in (self.row, self.root / (self.tip.revision + ".node")):
            raw = path.read_bytes()
            path.write_bytes(b"x" + raw[1:])
            with self.assertRaisesRegex(ValueError, "damaged"):
                self.step({})
            with self.assertRaises(ValueError):
                lab._build(self.root, self.cache, self.rev)
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                self.step({})
            path.write_bytes(raw)
            self.assertEqual(self.head.read_bytes(), before)

    def test_loss_rebuild_and_continuation(self):
        self.cache.rename(self.d / "lost")
        with self.assertRaises(FileNotFoundError):
            self.step({})
        self.cache.mkdir()
        self.assertEqual(lab._build(self.root, self.cache, self.rev), self.pin)
        rev, _, _ = self.step({"events": [self.b]})
        s = Segments.open(self.root, "main", expected=rev).record({"events": [self.c]})
        self.assertEqual(s.restore()["events"], [self.a, self.b, self.c])

    def test_bounds_before_publication(self):
        old = files(self.root), files(self.cache)
        for delta in (
            {"events": [dict(self.b, at="2040-01-01T00:00:00Z")]},
            {"identity": "other"},
            {"tasks": [""]},
            {"events": [dict(self.b, source="inherited:x")]},
        ):
            with self.assertRaises(ValueError):
                self.step(delta)
        for obj, key, limit, msg in (
            (segments, "MAX_NODES", 1, "snapshot"),
            (schema, "MAX_EVENTS", 1, "too many"),
            (schema, "MAX_HEADER", 350, "manifest"),
            (schema, "MAX_BODY", 1100, "archive"),
        ):
            with patch.object(obj, key, limit), self.assertRaisesRegex(ValueError, msg):
                self.step({"events": [self.b]})
        self.assertEqual(old, (files(self.root), files(self.cache)))

    def test_conflict_and_staged_readback(self):
        target = self.root / (store._digest(store._line(self.b)) + ".row")
        target.write_bytes(b"collision")
        with self.assertRaisesRegex(ValueError, "shared"):
            self.step({"events": [self.b]})
        self.assertEqual(target.read_bytes(), b"collision")
        target.unlink()
        stage = segments._stage

        def corrupt(*args):
            rev = stage(*args)
            target.write_bytes(b"wrong")
            return rev

        with (
            patch.object(segments, "_stage", corrupt),
            self.assertRaisesRegex(ValueError, "damaged"),
        ):
            self.step({"events": [self.b]})
        self.assertEqual(self.head.read_bytes(), store._line(self.rev))

    def test_reordered_blocks_and_misdirected_cache(self):
        self.rev, _, self.pin = self.step({"events": [self.b]})
        self.rev, _, self.pin = self.step({"events": [self.c]})
        directory = self.cache / (self.pin + ".lidx")
        raw = directory.read_bytes()
        name, rev, n, blocks = schema.decode(raw)
        self.assertEqual(len(blocks), 2)
        for wrong in (blocks[::-1], blocks[:-1], [blocks[0]] * 2):
            directory.write_bytes(store._line([name, rev, n, wrong]))
            with self.assertRaisesRegex(ValueError, "damaged index"):
                self.step({})
        directory.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "separate"):
            lab._build(self.root, self.root, self.rev)
        path = self.cache / (blocks[0] + ".block")
        copied = path.rename(self.d / "copy")
        path.symlink_to(copied)
        with self.assertRaises(OSError):
            self.step({})
        self.assertEqual(self.head.read_bytes(), store._line(self.rev))

    def test_interrupted_sync_and_index_readback(self):
        publish = store._publish

        def corrupt(p, chunks):
            publish(p, chunks)
            if p.suffix == ".lidx":
                p.write_bytes(b"x")

        with (
            patch("os.fsync", side_effect=OSError("fault")),
            self.assertRaisesRegex(OSError, "fault"),
        ):
            self.step({"events": [self.b]})
        with (
            patch.object(store, "_publish", corrupt),
            self.assertRaisesRegex(ValueError, "damaged index"),
        ):
            self.step({"events": [self.b]})
        self.assertEqual(self.head.read_bytes(), store._line(self.rev))
        self.assertEqual(
            Segments.open(self.root, "main", expected=self.rev).restore(),
            self.tip.restore(),
        )

    def test_competing_writer(self):
        def writer(ordinary):
            try:
                return (
                    self.tip.record({}).revision
                    if ordinary
                    else self.step({"tasks": ["wait"]})[0]
                )
            except ValueError as exc:
                self.assertIn("stale", str(exc))

        with ThreadPoolExecutor(2) as pool:
            winners = [r for r in pool.map(writer, [False, True]) if r]
        self.assertEqual(len(winners), 1)
        Segments.open(self.root, "main", expected=winners[0])

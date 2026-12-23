import tempfile
import unittest
from pathlib import Path

from agentsave import Segments, pages


def row(i):
    return {
        "at": "2045-04-04T01:01:01Z",
        "value": str(i),
        "source": "s",
        "topic": "t",
        "reason": "test",
    }


class Pack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.root = self.d / "root.aseg"
        self.base = Segments.create(
            self.root, {"identity": "reader", "working": "", "tasks": [], "events": []}
        )
        self.tip = self.base
        for i in range(18):
            self.tip = self.tip.record({"events": [row(i)]})

    def load(self):
        return pages.open_packed(self.root, "main", expected=self.tip.revision)

    def pack(self):
        return pages.pack(self.root, "main", expected=self.tip.revision)

    def test_roundtrip_and_immutable_reuse(self):
        self.assertEqual(self.pack(), 2)
        self.assertEqual(self.pack(), 0)
        a = self.load()
        self.assertEqual(a.restore(), self.tip.restore())
        a.export(self.d / "a")
        self.tip.export(self.d / "b")
        self.assertEqual((self.d / "a").read_bytes(), (self.d / "b").read_bytes())
        self.tip = a.record({"working": "next"})
        with self.assertRaises(ValueError):
            pages.open_packed(self.root, "main", expected=a.revision)
        self.assertEqual(self.pack(), 1)
        self.assertEqual(self.load().restore(), self.tip.restore())

    def test_damage_isolation(self):
        self.pack()
        p = self.root / (self.tip.revision + ".apage")
        p.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.load()
        self.assertEqual(
            Segments.open(self.root, "main", expected=self.tip.revision).restore(),
            self.tip.restore(),
        )
        with self.assertRaises(ValueError):
            self.pack()
        fork = self.base.branch("fork")
        pages.pack(self.root, "fork", expected=fork.revision)
        self.assertEqual(
            pages.open_packed(self.root, "fork", expected=fork.revision).restore(),
            fork.restore(),
        )

    def test_standalone_page_set_and_forgery(self):
        import zlib

        self.pack()
        p = self.root / (self.tip.revision + ".apage")
        raw = p.read_bytes()
        for f in self.root.iterdir():
            if f.suffix in (".node", ".row"):
                f.unlink()
        self.assertEqual(self.load().restore(), self.tip.restore())
        with self.assertRaises(FileNotFoundError):
            Segments.open(self.root, "main", expected=self.tip.revision)
        self.load().export(self.d / "out")
        self.tip.export(self.d / "ref")
        self.assertEqual((self.d / "out").read_bytes(), (self.d / "ref").read_bytes())
        blob = zlib.decompress(raw[len(pages.MAGIC) :])
        assert b"test" in blob
        for wire in [
            raw + b"x",
            raw[:-1],
            pages.MAGIC + zlib.compress(blob.replace(b"test", b"fake")),
            pages.MAGIC + zlib.compress(blob + b"{}\n"),
        ]:
            p.write_bytes(wire)
            with self.assertRaises(ValueError):
                self.load()
        p.write_bytes(raw)
        with self.assertRaises(ValueError):
            pages._inflate(p, 1)

    def test_shared_prefix_and_independent_tail(self):
        self.pack()
        fork = self.tip.branch("sibling").record({"events": [row(999)]})
        self.assertEqual(pages.pack(self.root, "sibling", expected=fork.revision), 1)
        tail = self.root / (self.tip.revision + ".apage")
        tail.write_bytes(b"bad")
        self.assertEqual(
            pages.open_packed(self.root, "sibling", expected=fork.revision).restore(),
            fork.restore(),
        )
        (shared,) = [
            f
            for f in self.root.glob("*.apage")
            if f.stem not in (fork.revision, self.tip.revision)
        ]
        shared.unlink()
        with self.assertRaises(FileNotFoundError):
            pages.open_packed(self.root, "sibling", expected=fork.revision)
        self.assertEqual(
            Segments.open(self.root, "sibling", expected=fork.revision).restore(),
            fork.restore(),
        )

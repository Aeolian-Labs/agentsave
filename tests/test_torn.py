import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from agentsave import Slot, _graph, restore, save, verify  # noqa: F401
from agentsave import timeline as tl_mod

T0 = datetime(2040, 6, 1, tzinfo=UTC)
ts = lambda s: (T0 + timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ")


class TornTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.path = self.d / "slot.atime"
        s = Slot.create(self.path, identity="torn")
        for i in range(30):
            s.beat("f", f"s{i}", at=ts(i // 2), pos=f"{i},{i}")
            if i % 4 == 0:
                s.anchor(f"F{i}".encode(), at=ts(i // 2))
        s.scene("m15", working="half")
        self.good = self.path.read_bytes()
        self.raw = Slot.open(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, b: bytes) -> Path:
        p = self.d / "bad.atime"
        p.write_bytes(b)
        return p

    def test_every_truncation_point_fails_cleanly(self):
        n = len(self.good)
        cuts = sorted({0, 1, 15, 16, 17, 40, 79, 80, 81, n // 3, n // 2, n - 40, n - 1})
        for cut in cuts:
            bad = self._write(self.good[:cut])
            with self.assertRaises(ValueError):
                Slot.open(bad)
            self.assertEqual(bad.read_bytes(), self.good[:cut])  # read path never rewrites
        # the reader itself still opens the untouched file
        self.assertEqual(tl_mod.Timeline.open(str(self.path)).revision, self.raw.revision)

    def test_single_byte_flips_fail_tag(self):
        n = len(self.good)
        for pos in (0, 5, 16, 17, 30, 79, 81, n // 2, n - 2):
            b = bytearray(self.good)
            b[pos] ^= 0x01
            if b[pos] == 0x0A and pos > 80:
                b[pos] = ord("X")  # keep it one line
            with self.assertRaises(ValueError):
                Slot.open(self._write(bytes(b)))

    def test_valid_json_with_bogus_op_fails_replay(self):
        import json

        tag = self.good[: len(tl_mod.MAGIC) + 65]
        body = self.good[len(tag):]
        steps = json.loads(body)
        steps.append({"op": "bogus"})
        new_body = json.dumps(steps, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        blob = tl_mod._tag(new_body) + new_body
        bad = self._write(blob)
        with self.assertRaisesRegex(ValueError, "invalid timeline operation|not the expected|invalid"):
            Slot.open(bad)

    def test_leftover_temp_file_is_ignored(self):
        (self.d / ".agentsave-abc123").write_bytes(b"garbage \x00\xff")
        s = Slot.open(self.path)
        s.beat("y", "s99", at=ts(50)).flush()
        self.assertEqual(s.summary()["events"], self.raw.summary()["events"] + 1)

    def test_save_verify_catches_tamper(self):
        asav = self.d / "x.asav"
        s = Slot.open(self.path)
        pin = s.export(asav)
        self.assertEqual(verify(asav, expected=pin)["archive"], "complete")
        b = bytearray(asav.read_bytes())
        b[-10] ^= 0x01
        asav.write_bytes(bytes(b))
        with self.assertRaises(ValueError):
            restore(asav, expected=pin)
        with self.assertRaises(ValueError):
            restore(asav, expected=pin, full=True)

    def test_wrong_expected_pin(self):
        with self.assertRaises(ValueError):
            Slot.open(self.path, expected="sha256:" + "0" * 64)
        with self.assertRaises(ValueError):
            Slot.open(self.path, expected="sha256:" + "0" * 60)


if __name__ == "__main__":
    unittest.main()

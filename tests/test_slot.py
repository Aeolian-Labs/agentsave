import hashlib
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import agentsave
from agentsave import Slot, _graph, recall, restore, schema, verify


def ts(sec):
    return (datetime(2040, 6, 1, tzinfo=UTC) + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")


class SlotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.slot = self.d / "slot.atime"

    def tearDown(self):
        self.tmp.cleanup()

    def test_caps_and_version(self):
        self.assertEqual((_graph.MAX_STEPS, _graph.MAX_NODES, _graph.MAX_REPLAY), (1024, 256, 128 * 1024 * 1024))
        self.assertEqual((schema.MAX_EVENTS, schema.MAX_BODY, schema.MAX_HEADER), (32768, 64 * 1024 * 1024, 8 * 1024 * 1024))
        ver = agentsave.__version__
        self.assertRegex(ver, r"^\d+\.\d+\.\d+$")
        self.assertIn(f"## [{ver}]", (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text())
        self.assertIn("Slot", agentsave.__all__)

    def test_beat_and_anchor_buffer_until_flush(self):
        s = Slot.create(self.slot)
        self.assertEqual(s.summary()["events"], 0)
        ref = s.beat("f", "aa11", at=ts(0), pos="1,2").anchor(b"FRAME-A", at=ts(0))
        self.assertEqual(ref, "fr:" + hashlib.sha256(b"FRAME-A").hexdigest()[:16])
        self.assertEqual(s.summary()["events"], 0)  # still buffered, but warm() sees it
        warm = json.loads(s.warm())
        self.assertEqual(warm["pos"], "1,2")
        self.assertEqual(warm["anchors"], [[ts(0), ref]])
        s.flush(working="scene 0")
        self.assertEqual(s.summary()["events"], 3)
        self.assertEqual(s.summary()["working"], "scene 0")

    def test_anchor_blob_roundtrip_and_reuse(self):
        s = Slot.create(self.slot)
        ref = s.anchor(b"FRAME-B", at=ts(1))
        self.assertEqual(s.blob(ref), b"FRAME-B")
        self.assertEqual(s.blob(ref[3:]), b"FRAME-B")
        self.assertEqual(s.anchor(b"FRAME-B", at=ts(2)), ref)  # same bytes, same ref, no rewrite
        self.assertEqual(sorted(p.name for p in s.blobs.iterdir()), [ref[3:]])
        with self.assertRaises(ValueError):
            s.anchor(b"", at=ts(3))
        (s.blobs / ref[3:]).write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            s.anchor(b"FRAME-B", at=ts(4))
        with self.assertRaises(ValueError):
            s.blob("fr:zzzz")

    def test_validation_and_time_order(self):
        s = Slot.create(self.slot)
        with self.assertRaises(ValueError):
            s.beat("f", "seed")  # first beat needs `at`
        s.beat("f", "s1", at=ts(10))
        with self.assertRaises(ValueError):
            s.beat("f", "s2", at=ts(9))  # backwards
        s.beat("f", "s2", at=ts(10))  # equal time is fine (list order breaks ties)
        with self.assertRaises(ValueError):
            s.beat("", "s3", at=ts(11))
        with self.assertRaises(ValueError):
            s.beat("f", "", at=ts(11))
        s.flush()
        self.assertEqual(s.summary()["events"], 2)

    def test_scene_snapshot_and_branch_roundtrip(self):
        s = Slot.create(self.slot)
        for i in range(10):
            s.beat("f", f"s{i}", at=ts(i), pos=f"{i},0")
        s.flush(working="m10")
        s.timeline = s.timeline.snapshot("m10")
        for i in range(10, 20):
            s.beat("r", f"s{i}", at=ts(i), pos=f"{i},1")
        s.scene("m20", working="m20")
        self.assertEqual(s.summary()["pos"], "19,1")
        s.branch_from("m10", "whatif")
        s.beat("l", "w0", at=ts(10), pos="0,9").scene("whatif10", working="whatif")
        self.assertEqual(s.summary()["pos"], "0,9")
        s.switch("main")
        self.assertEqual(s.summary()["pos"], "19,1")
        self.assertEqual(s.summary()["events"], 40)

    def test_warm_packet_shape_and_budget(self):
        s = Slot.create(self.slot)
        for i in range(12):
            s.beat("f", f"s{i}", at=ts(i), pos=f"{i},0")
            if i % 3 == 0:
                s.anchor(f"F{i}".encode(), at=ts(i))
        s.flush()
        doc = json.loads(s.warm(k=2))  # anchors at 0,3,6,9 -> last two, floor 6
        self.assertEqual([a[0] for a in doc["anchors"]], [ts(6), ts(9)])
        self.assertEqual([t[0] for t in doc["tail"]],
                         [ts(6), ts(6), ts(7), ts(7), ts(8), ts(8), ts(9), ts(9), ts(10), ts(10), ts(11), ts(11)])
        self.assertEqual(doc["tail"][0][1:], ["input", "f", "seed:s6"])
        self.assertEqual(doc["pos"], "11,0")
        raw = s.warm(k=8, budget=300)
        self.assertLessEqual(len(raw), 300)
        self.assertTrue(raw.endswith(b"\n"))
        self.assertEqual(json.loads(raw)["pos"], "11,0")
        self.assertGreaterEqual(len(json.loads(raw)["anchors"]), 1)
        with self.assertRaises(ValueError):
            s.warm(k=0)
        with self.assertRaises(ValueError):
            s.warm(k=1, budget=32)

    def test_export_verify_restore_and_env(self):
        s = Slot.create(self.slot, identity="town", tasks=["find key"])
        for i in range(6):
            s.beat("fygrl"[(i * 2) % 5], f"c{i}", at=ts(i), pos=f"{i},{i}",
                   extra=[("world.beat", f"b{i}", "director", "scripted")])
        s.flush()
        slot_asav = self.d / "slot.asav"
        pin = s.export(slot_asav)
        self.assertEqual(verify(slot_asav, expected=pin)["archive"], "complete")
        full = restore(slot_asav, expected=pin, full=True)
        self.assertEqual(full["identity"], "town")
        self.assertEqual(len(full["events"]), 18)
        self.assertEqual(recall(slot_asav, "world.pos", as_of=ts(3))["value"], "3,3")
        self.assertEqual(recall(slot_asav, "world.beat")["value"], "b5")

    def test_big_slot_32768_events_and_refusal(self):
        s = Slot.create(self.slot)
        beats = 16384  # 2 events per beat = 32768
        for i in range(beats):
            s.beat("f", f"s{i}", at=ts(i), pos=f"{i},0")
            if (i + 1) % 2048 == 0:
                s.flush()
        s.flush()
        self.assertEqual(s.summary()["events"], 32768)
        pin = s.export(self.d / "big.asav")
        self.assertEqual(restore(self.d / "big.asav", expected=pin)["event_count"], 32768)
        s.beat("f", "over", at=ts(beats))
        with self.assertRaises(ValueError):
            s.flush()

    def test_node_cap(self):
        s = Slot.create(self.slot)
        with mock.patch.object(_graph, "MAX_NODES", 3):
            s.beat("f", "a", at=ts(0)).flush()
            s.beat("f", "b", at=ts(1)).flush()
            s.beat("f", "c", at=ts(2))
            with self.assertRaises(ValueError):
                s.flush()
            self.assertEqual(len(s._pending), 1)  # pending survives the refusal
        self.assertEqual((_graph.MAX_NODES, _graph.MAX_STEPS), (256, 1024))


if __name__ == "__main__":
    unittest.main()

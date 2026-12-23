import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from agentsave import Recorder, Slot, chapters

T0 = datetime(2040, 6, 1, tzinfo=UTC)
MODEL = {"name": "oasis-dit-1.3", "digest": "sha256:" + "ab12cd34" * 8,
         "sampler": {"steps": 4, "cfg": 1, "ctx_chunks": 8, "fps": 2, "anchor_every": 4, "height": 180, "width": 320}}


def ts(sec):
    return (T0 + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.slot = self.d / "slot.atime"

    def tearDown(self):
        self.tmp.cleanup()

    def run_rec(self, s, chunks=40, anchor_every=4, scene_every=20, model=MODEL, t0=0.0):
        r = Recorder(s, anchor_every=anchor_every, scene_every=scene_every, model=model)
        for i in range(chunks):
            at = ts(t0 + i // 2)
            r.step("fygrl"[i % 5], f"s{i:02d}", at=at, frame=f"F{i}".encode() if i % 1 == 0 else None,
                   pos=f"{i},{i}", note=f"pos {i},{i}")
        return r


class ModelPinTests(Base):
    def test_model_event_emitted_once_before_first_input(self):
        s = Slot.create(self.slot, model=MODEL)
        self.assertIsNone(s.model())  # lazy: nothing until the first beat
        s.beat("f", "s0", at=ts(0))
        s.anchor(b"F0", at=ts(0))
        s.beat("y", "s1", at=ts(1)).flush()
        evs = s.timeline.restore(full=True)["events"]
        self.assertEqual([e["topic"] for e in evs], ["model", "input", "frame.anchor", "input"])
        self.assertEqual(s.model(), MODEL)
        self.assertEqual(json.loads(evs[0]["reason"])["sampler"], MODEL["sampler"])
        self.assertEqual(len([e for e in evs if e["topic"] == "model"]), 1)

    def test_model_survives_reopen_export_and_expect_model(self):
        s = Slot.create(self.slot, model=MODEL)
        s.beat("f", "s0", at=ts(0), pos="1,1").flush()
        self.assertEqual(Slot.open(self.slot).model(), MODEL)
        self.assertEqual(Slot.open(self.slot, expect_model=MODEL["digest"]).model()["name"], MODEL["name"])
        self.assertEqual(Slot.open(self.slot, expect_model=MODEL["name"]).model()["digest"], MODEL["digest"])
        with self.assertRaisesRegex(ValueError, "model mismatch"):
            Slot.open(self.slot, expect_model="sha256:" + "0" * 64)
        with self.assertRaisesRegex(ValueError, "model mismatch"):
            Slot.open(self.slot, expect_model="other-model")
        # no pin at all: an expectation is refused, plain open is fine
        bare = self.d / "bare.atime"
        b = Slot.create(bare).beat("f", "s0", at=ts(0)).flush()
        self.assertIsNone(b.model())
        Slot.create(self.d / "x.atime")
        Slot.open(bare)
        with self.assertRaisesRegex(ValueError, "no model pin"):
            Slot.open(bare, expect_model=MODEL["digest"])

    def test_model_validation_and_refuse_change(self):
        bad = [
            {"name": "m"},
            {"digest": "sha256:" + "a" * 8},
            {"name": "bad name!", "digest": "sha256:" + "a" * 8},
            {"name": "ok", "digest": "sha1:abcd1234"},
            {"name": "ok", "digest": "sha256:XYZ"},
            {"name": "ok", "digest": "sha256:" + "a" * 8, "sampler": {"nested": {}}},
            {"name": "ok", "digest": "sha256:" + "a" * 8, "extra": 1},
        ]
        for m in bad:
            with self.assertRaises(ValueError):
                s = Slot.create(self.d / f"m{len(list(self.d.iterdir()))}.atime", model=m)
                s.set_model(m)
        s = Slot.create(self.d / "ok.atime", model=MODEL)
        s.set_model(MODEL)  # same model twice is fine
        with self.assertRaisesRegex(ValueError, "already pinned"):
            s.set_model({"name": "other", "digest": "sha256:" + "9" * 8})
        s.beat("f", "s0", at=ts(0)).flush()
        with self.assertRaisesRegex(ValueError, "already pinned"):
            s.set_model({"name": "other", "digest": "sha256:" + "9" * 8})

    def test_warm_and_context_carry_model(self):
        s = Slot.create(self.slot, model=MODEL)
        self.run_rec(s, chunks=12, anchor_every=4, scene_every=6)
        warm = json.loads(s.warm(3))
        self.assertEqual(warm["model"], MODEL)
        ctx = s.context(3)
        self.assertEqual(ctx["v"], "worldmodel/ctx-1")
        self.assertEqual(ctx["model"], MODEL)
        self.assertEqual(len(ctx["frames"]), 3)
        self.assertEqual(ctx["frames"][-1][1][:3], "fr:")
        self.assertEqual(len(ctx["actions"]), 12)  # floor ts(0): all 12 chunks
        self.assertEqual(ctx["actions"][0][2], "s00")
        self.assertEqual(ctx["pos"], "11,11")
        self.assertEqual(ctx["t1"], ts(5))
        self.assertEqual([p[1] for p in ctx["pos_trail"]][-1], "11,11")


class RecorderTests(Base):
    def test_recorder_matches_manual_loop_and_snapshots(self):
        s = Slot.create(self.slot, model=MODEL)
        r = self.run_rec(s, chunks=40, anchor_every=4, scene_every=20)
        events = s.timeline.restore(full=True)["events"]
        anchors = [e for e in events if e["topic"] == "frame.anchor"]
        self.assertEqual(len(anchors), 10)  # chunks 0,4,...,36
        st = s.timeline.status()
        self.assertEqual(sorted(n for n in st["snapshots"] if n != "spawn"), ["c20", "c40"])
        self.assertEqual(s.model(), MODEL)
        self.assertEqual(r.n, 40)
        # close() flushes the partial scene; second close with name snapshots
        for i in range(40, 45):
            r.step("f", f"t{i}", at=ts(i // 2))
        self.assertEqual(s.summary()["events"], len(events))
        out = r.close("tail", note="done")
        self.assertEqual(out.timeline.status()["snapshots"].get("tail"), out.timeline.status()["node"])

    def test_anchor_offset_and_validation(self):
        s = Slot.create(self.slot)
        r = Recorder(s, anchor_every=3, scene_every=0, anchor_offset=False)
        for i in range(6):
            r.step("f", f"s{i}", at=ts(i // 2), frame=f"F{i}".encode())
        r.close()
        anchors = [e for e in s.timeline.restore(full=True)["events"] if e["topic"] == "frame.anchor"]
        self.assertEqual(len(anchors), 2)  # chunks 2 and 5
        self.assertEqual(len(s.timeline.status()["snapshots"]), 1)  # spawn only
        for bad in ({"anchor_every": 0}, {"anchor_every": "4"}, {"scene_every": -1}, {"label": "1bad"}, {"label": "bad label"}):
            with self.assertRaises(ValueError):
                Recorder(s, **bad)

    def test_resume_from_context_into_new_slot(self):
        s = Slot.create(self.slot, model=MODEL)
        self.run_rec(s, chunks=24, anchor_every=4, scene_every=12)
        ctx = s.context(3)
        self.assertEqual(len(ctx["frames"]), 3)
        # the "new process": context + last frames is everything the worker needs
        self.assertTrue(all(ctx["actions"][i][2].startswith("s") for i in range(len(ctx["actions"]))))
        self.assertEqual(ctx["actions"][-1][2], "s23")
        self.assertEqual([f[0] for f in ctx["frames"]], [ts(6), ts(8), ts(10)])  # anchors at chunks 12,16,20
        self.assertEqual(ctx["t0"], ts(6))
        self.assertEqual(len(ctx["actions"]), 12)  # chunks 12..23


class RollTests(Base):
    def test_roll_creates_chapter_manifest_and_resumes_context(self):
        s = Slot.create(self.slot, model=MODEL)
        self.run_rec(s, chunks=24, anchor_every=4, scene_every=12)
        old_pin = s.pin
        n2 = s.roll()
        self.assertEqual(n2.path.name, "ch02.atime")
        man = chapters(self.d)
        self.assertEqual(man["v"], "chapters/1")
        self.assertEqual([c["file"] for c in man["chapters"]], ["slot.atime", "ch02.atime"])
        self.assertEqual(man["chapters"][0]["pin"], old_pin)
        self.assertEqual(man["chapters"][1]["prev"], 1)
        self.assertEqual(man["chapters"][1]["model_digest"], MODEL["digest"])
        self.assertEqual(man["blobs"], Path(str(self.slot) + ".blobs").name)
        # new chapter: model pin, copied anchors (resume), chapter.start, tail actions
        evs = n2.timeline.restore(full=True)["events"]
        topics = [e["topic"] for e in evs]
        self.assertEqual(topics[0], "model")
        self.assertIn("chapter.start", topics)
        self.assertEqual(evs[topics.index("chapter.start")]["value"], "slot.atime")
        anchors = [e for e in evs if e["topic"] == "frame.anchor"]
        self.assertEqual(len(anchors), 6)  # all 6 anchors of ch1 (k=8 > 6)
        tail_inputs = [e for e in evs if e["topic"] == "input"]
        self.assertTrue(any(e["value"] == "y" for e in tail_inputs))
        self.assertEqual(n2.model(), MODEL)
        # blobs are shared: resume anchors read from the same dir
        self.assertEqual(n2.blob(anchors[-1]["value"]), s.blob(anchors[-1]["value"]))
        # continue playing in ch02
        r = Recorder(n2, anchor_every=4, scene_every=12)
        for i in range(12):
            r.step("f", f"n{i}", at=ts(100 + i // 2), frame=f"N{i}".encode(), pos=f"{i},{i}")
        r.close()
        self.assertEqual(Slot.open_latest(self.d, expect_model=MODEL["digest"]).pin, n2.pin)
        with self.assertRaises(ValueError):
            Slot.open_latest(self.d, expect_model="sha256:" + "0" * 8)
        # rolling an old chapter is refused; current is fine
        with self.assertRaisesRegex(ValueError, "not the latest chapter"):
            Slot.open(self.d / "slot.atime").roll()
        n3 = n2.roll()
        self.assertEqual(n3.path.name, "ch03.atime")
        self.assertEqual(len(chapters(self.d)["chapters"]), 3)

    def test_roll_empty_is_refused(self):
        s = Slot.create(self.slot, model=MODEL)
        with self.assertRaisesRegex(ValueError, "nothing to roll"):
            s.roll()


class GcTests(Base):
    def test_gc_orphans_branch_only_and_dry_run(self):
        s = Slot.create(self.slot, model=MODEL)
        self.run_rec(s, chunks=8, anchor_every=4, scene_every=0)
        s.scene("m4", working="main half")
        # alt branch from m4 with its own anchors
        s.branch_from("m4", "alt")
        for i in range(8, 12):
            s.beat("r", f"w{i}", at=ts(i // 2), pos="9,9").anchor(f"W{i}".encode(), at=ts(i // 2))
        s.flush()
        alt_refs = {e["value"][3:] for e in s.timeline.restore(full=True)["events"] if e["topic"] == "frame.anchor"}
        s.switch("main")
        main_refs = {e["value"][3:] for e in s.timeline.restore(full=True)["events"] if e["topic"] == "frame.anchor"}
        self.assertTrue(alt_refs - main_refs)
        orphan = "deadbeefdeadbeef"
        (s.blobs / orphan).write_bytes(b"orphan")
        (s.blobs / "notes.txt").write_text("not a blob")
        dry = s.gc(dry_run=True)
        self.assertEqual(dry["removed"], [orphan])
        self.assertTrue((s.blobs / orphan).exists())
        self.assertEqual(s.gc(aggressive=False)["bytes"], len(b"orphan"))
        self.assertFalse((s.blobs / orphan).exists())
        self.assertTrue((s.blobs / "notes.txt").exists())  # non-blob files untouched
        self.assertTrue(all((s.blobs / r).exists() for r in main_refs | alt_refs))  # conservative keeps alt anchors
        gone = s.gc(aggressive=True)
        self.assertEqual(set(gone["removed"]), alt_refs - main_refs)
        self.assertTrue(all((s.blobs / r).exists() for r in main_refs))
        again = s.gc(aggressive=True)
        self.assertEqual(again["removed"], [])


if __name__ == "__main__":
    unittest.main()

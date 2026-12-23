import json
import tempfile
import unittest
from pathlib import Path

from agentsave import bridge, core, hermes, life

PROFILE = {"name": "Nova", "owner": "Example Owner", "persona": "You are Nova, a careful test assistant."}
NOTES = ["entry one", "entry two", "entry three"]


def self_files(d: Path):
    (d / "self").mkdir(parents=True)
    (d / "self/appearance.md").write_text("plain grey coat\n")
    (d / "self/state.json").write_text("{}\n")
    return d / "self"


def fake_home(d: Path):
    (d / "memories").mkdir(parents=True)
    (d / "self").mkdir()
    (d / "config.yaml").write_text("personalities:\n  assistant: 'You are a careful assistant.'\n")
    (d / "memories/MEMORY.md").write_text("entry one\n§\nentry two\n§\nentry three\n")
    (d / "self/appearance.md").write_text("plain grey coat\n")
    return d


class Core(unittest.TestCase):
    def test_export_verify_restore_and_tamper(self):
        with tempfile.TemporaryDirectory() as t:
            b = Path(t) / "nova.core"
            pins = core.export(b, PROFILE, notes=NOTES, self_dir=self_files(Path(t)), at="2026-12-01T00:00:00Z")
            self.assertEqual(pins["events"], 6)
            v = core.verify(b)
            self.assertEqual(v["checkpoint"], pins["checkpoint"])
            self.assertEqual(v["summary"]["name"], "Nova")
            self.assertEqual(v["summary"]["owner"], "Example Owner")
            r = core.restore(b, Path(t) / "copy.core")
            self.assertEqual(r["checkpoint"], pins["checkpoint"])
            ident = json.loads((b / "identity.json").read_text())
            self.assertEqual(ident, PROFILE)
            self.assertTrue((b / "self/appearance.md").is_file())
            self.assertEqual((b / "memory-notes.md").read_text(), "entry one\n§\nentry two\n§\nentry three")
            # tamper
            (b / "memory-notes.md").write_text("tampered\n")
            with self.assertRaises(AssertionError):
                core.verify(b)

    def test_profile_validation(self):
        with tempfile.TemporaryDirectory() as t:
            b = Path(t) / "bad.core"
            with self.assertRaises(ValueError):
                core.export(b, {"name": "Nova", "owner": "Example Owner"}, at="2026-12-01T00:00:00Z")
            with self.assertRaises(ValueError):
                core.export(b, {**PROFILE, "persona": "  "})
            with self.assertRaises(ValueError):
                core.export(b, {**PROFILE, "name": 7})
            self.assertFalse(b.exists())

    def test_policy_revision_accept_and_cancel(self):
        with tempfile.TemporaryDirectory() as t:
            b = Path(t) / "nova.core"
            core.export(b, PROFILE, notes=NOTES)
            core.accept(b, "P2", "second policy")
            core.settle(b, True)
            pol = json.loads((b / "policy.json").read_text())
            self.assertEqual(pol["current"], "P2")
            self.assertEqual(pol["versions"]["P2"]["text"], "second policy")
            core.verify(b)  # resealed
            core.accept(b, "P3", "third policy")
            core.settle(b, False)
            pol = json.loads((b / "policy.json").read_text())
            self.assertEqual(pol["current"], "P2")
            self.assertNotIn("P3", pol["versions"])
            self.assertEqual([h["accepted"] for h in pol["history"]], [True, False])
            self.assertFalse((b / "policy.pending").exists())
            core.verify(b)

    def test_trace_family_and_rows(self):
        with tempfile.TemporaryDirectory() as t:
            b = Path(t) / "nova.core"
            core.export(b, PROFILE, notes=NOTES)
            fam = core.trace(b, 1)["history"]
            self.assertEqual([x["row"] for x in fam], [1])
            fam2 = core.trace(b, 4)["history"]
            self.assertEqual([x["event"]["topic"] for x in fam2], ["memory-note-01"])
            self.assertEqual(fam2[0]["event"]["source"], "memory-notes")

    def test_export_refuses_existing(self):
        with tempfile.TemporaryDirectory() as t:
            b = Path(t) / "nova.core"
            core.export(b, PROFILE, notes=NOTES)
            with self.assertRaises(FileExistsError):
                core.export(b, PROFILE, notes=NOTES)

    def test_rebuild_keeps_identity(self):
        with tempfile.TemporaryDirectory() as t:
            b = Path(t) / "nova.core"
            core.export(b, PROFILE, notes=NOTES)
            ev = [e for e in life.bundle_events(b) if e["topic"] != "memory-note-03"]
            out = Path(t) / "trimmed.core"
            pins = core.rebuild(b, out, ev)
            self.assertEqual(pins["events"], 5)
            self.assertEqual(core.verify(out)["summary"]["name"], "Nova")


class BridgeTail(unittest.TestCase):
    def test_tail_file_drives_frame(self):
        with tempfile.TemporaryDirectory() as t:
            b = Path(t) / "nova.core"
            core.export(b, PROFILE, notes=NOTES, tail_text="Answer briefly from the bundle.")
            self.assertEqual((b / "tail.txt").read_text(), "Answer briefly from the bundle.\n")
            frame = bridge.build_frame(b)
            self.assertIn("You are Nova.", frame)
            self.assertTrue(frame.endswith("Answer briefly from the bundle."))
            other = bridge.build_frame(b, mapping_tail="Explicit tail.")
            self.assertTrue(other.endswith("Explicit tail."))

    def test_default_tail_is_generic(self):
        with tempfile.TemporaryDirectory() as t:
            b = Path(t) / "nova.core"
            core.export(b, PROFILE, notes=NOTES)
            self.assertFalse((b / "tail.txt").exists())
            self.assertTrue(bridge.build_frame(b).endswith(bridge.MAPPING_TAIL))


class HermesAdapter(unittest.TestCase):
    def test_export_from_hermes_home(self):
        with tempfile.TemporaryDirectory() as t:
            home = fake_home(Path(t) / "home")
            b = Path(t) / "assistant.core"
            pins = hermes.export(b, home, "assistant", name="Nova", owner="Example Owner", at="2026-12-01T00:00:00Z")
            v = core.verify(b)
            self.assertEqual(v["summary"]["name"], "Nova")
            self.assertEqual(v["summary"]["persona"], "You are a careful assistant.")
            ident = json.loads((b / "identity.json").read_text())
            self.assertEqual(ident["owner"], "Example Owner")
            self.assertTrue((b / "self/appearance.md").is_file())
            self.assertEqual(pins["events"], 7)

    def test_profile_json_supplies_identity(self):
        with tempfile.TemporaryDirectory() as t:
            home = fake_home(Path(t) / "home")
            p = Path(t) / "profile.json"
            p.write_text(json.dumps(PROFILE))
            b = Path(t) / "filled.core"
            hermes.export(b, home, profile_path=p, at="2026-12-01T00:00:00Z")
            ident = json.loads((b / "identity.json").read_text())
            self.assertEqual(ident, PROFILE)

    def test_hermes_requires_identity(self):
        with tempfile.TemporaryDirectory() as t:
            home = fake_home(Path(t) / "home")
            with self.assertRaises(ValueError):
                hermes.export(Path(t) / "x.core", home, "assistant", owner="Example Owner")
            with self.assertRaises(ValueError):
                hermes.export(Path(t) / "x.core", home, "assistant", name="Nova")
            with self.assertRaises(ValueError):
                hermes.export(Path(t) / "x.core", home, "missing", name="Nova", owner="Example Owner")


if __name__ == "__main__":
    unittest.main()

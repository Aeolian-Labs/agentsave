import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from agentsave import core, life

PROFILE = {"name": "Nova", "owner": "Example Owner", "persona": "You are Nova, a careful test assistant."}
NOTES = "first note about harbor ferries\n§\nsecond note about rail bridges\n"
OLD_NOTES = "older note about the harbor tide table\n§\nolder note about the ferry schedule\n"


def fixture(d: Path):
    """A temporary sessions database and notes file with one dated backup."""
    (d / "memories").mkdir(parents=True)
    db = sqlite3.connect(d / "state.db")
    db.execute("create table sessions(id text,title text,model text,started_at real,message_count int)")
    db.execute("create table messages(session_id text, role text, content text)")
    db.execute("insert into sessions values('s1','Ran the tunnel maintenance round-trip','local-model',?,12)", (time.time() - 120,))
    db.execute("insert into sessions values('s2','Reviewed the ferry timetable change','local-model',?,4)", (time.time() - 3600,))
    db.execute("insert into messages values('s1','user','Please fuse this session into the ledger now')")
    db.commit()
    db.close()
    notes = d / "memories/MEMORY.md"
    notes.write_text(NOTES)
    (d / "memories/MEMORY.md.bak-2026-11-02-101500").write_text(OLD_NOTES)
    return d / "state.db", notes


class Life(unittest.TestCase):
    def test_events_are_dated_and_generic(self):
        with tempfile.TemporaryDirectory() as t:
            sessions, notes = fixture(Path(t))
            ev = life.events(sessions=sessions, notes=notes, days=7)
            self.assertEqual(sum(1 for e in ev if e["topic"] == "session"), 2)
            snaps = [e for e in ev if e["topic"] == "memory-snapshot"]
            self.assertEqual(len(snaps), 2)
            backup = next(e for e in snaps if e["source"].startswith("backup:"))
            self.assertEqual(backup["at"], "2026-11-02T10:15:00Z")
            self.assertTrue(backup["value"].startswith("2 notes: "))
            self.assertIn("harbor tide table", backup["value"])
            current = next(e for e in snaps if e["source"] == "current")
            self.assertIn("rail bridges", current["value"])
            self.assertTrue(all(e["at"].endswith("Z") for e in ev))

    def test_export_verify_and_context(self):
        with tempfile.TemporaryDirectory() as t:
            sessions, notes = fixture(Path(t))
            out = Path(t) / "life.core"
            pins = life.export(out, PROFILE, sessions=sessions, notes=notes, days=7, at="2026-12-01T00:00:00Z")
            self.assertGreater(pins["events"], 6)
            core.verify(out)
            ctx = life.context(out, "What did the notes on 2026-11-02 say about the harbor tide?")
            self.assertIn("2026-11-02", ctx)
            line = next(line for line in ctx.splitlines() if line.startswith("[2026-11-02"))
            self.assertIn("harbor tide table", line)

    def test_fuse_and_view(self):
        with tempfile.TemporaryDirectory() as t:
            sessions, notes = fixture(Path(t))
            b = Path(t) / "life.core"
            life.export(b, PROFILE, notes=notes, at="2026-12-01T00:00:00Z")
            f = Path(t) / "fused.core"
            r = life.fuse(b, f, "s1", sessions_db=sessions)
            self.assertTrue(r["fused"])
            core.verify(f)
            ctx = life.context(f, "What did the tunnel maintenance round-trip session do?", 6)
            self.assertIn("Ran the tunnel maintenance round-trip", ctx)
            self.assertFalse(life.fuse(f, Path(t) / "again.core", "s1", sessions_db=sessions)["fused"])
            v = Path(t) / "view.core"
            rv = life.view(f, v, drop=["session:"])
            core.verify(v)
            self.assertEqual(rv["events"], r["events"] - 1)
            self.assertFalse(any(e["topic"] == "session" for e in life.bundle_events(v)))

    def test_jsonl_sessions(self):
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / "sessions.jsonl"
            t1, t2 = time.time() - 60, time.time() - 30 * 86400
            src.write_text(
                f'{{"id":"j1","title":"JSONL session one","model":"m","started_at":{t1},"message_count":2}}\n'
                f'{{"id":"j2","title":"Old JSONL session","model":"m","started_at":{t2},"message_count":1}}\n'
            )
            ev = life.session_events(src, days=7)
            self.assertEqual([e["value"] for e in ev], ["JSONL session one"])
            self.assertEqual(ev[0]["source"], "session:j1")

    def test_fuse_requires_session(self):
        with tempfile.TemporaryDirectory() as t:
            sessions, notes = fixture(Path(t))
            b = Path(t) / "life.core"
            life.export(b, PROFILE, notes=notes, at="2026-12-01T00:00:00Z")
            with self.assertRaises(ValueError):
                life.fuse(b, Path(t) / "missing.core", "nope", sessions_db=sessions)
            with self.assertRaises(ValueError):
                life.fuse(b, Path(t) / "no-db.core", "s1")


if __name__ == "__main__":
    unittest.main()

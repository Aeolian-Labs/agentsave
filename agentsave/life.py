"""Dated ledger: notes snapshots and session logs imported as dated events.

Two generic sources, no agent-specific constants:

* ``notes``: a notes file whose entries are separated by ``§`` (``sep`` can be
  changed).  Backups named ``<file>.bak-YYYY-MM-DD[-HHMMSS]`` become dated
  ``memory-snapshot`` rows; the current file is recorded with today's date.
* ``sessions``: a SQLite database with a ``sessions(id, title, model,
  started_at, message_count)`` table, or a JSONL file with those keys.  Each
  row becomes one ``session`` event.

``life.events()`` merges both as dated events, ``life.export()`` writes them
into an AgentCore bundle, ``life.fuse()`` appends one session to an existing
bundle, ``life.view()`` removes events by source prefix and ``life.context()``
returns an evidence packet for a question.
"""

import datetime as dt
import glob
import json
import os
import re
import sqlite3
from pathlib import Path

from . import core

SNAP_AT = "12:00:00"
BACKUP_RE = r"\.bak-(\d{4})-?(\d{2})-?(\d{2})(?:-(\d{2})(\d{2})(\d{2}))?"
PREVIEW_CHARS = 300


def _iso(ts=None, day=None, clock=SNAP_AT):
    # wall-clock timestamps (host local time) labelled Z to fit the strict AgentSave schema
    if ts is not None:
        return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{day}T{clock}Z"


def _rows(source):
    """Yield (id, title, model, started_at, message_count) from sqlite or JSONL."""
    src = Path(source)
    if src.suffix.lower() in (".jsonl", ".ndjson"):
        for line in src.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            yield (
                str(row.get("id", "")),
                row.get("title"),
                row.get("model"),
                float(row.get("started_at", 0)),
                int(row.get("message_count", 0)),
            )
        return
    db = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    try:
        yield from db.execute(
            "select id,title,model,started_at,message_count from sessions "
            "where title is not null and title!='' order by started_at"
        )
    finally:
        db.close()


def session_events(source, days=7):
    """Dated ``session`` events for rows started within the last ``days`` days."""
    since = dt.datetime.now().timestamp() - days * 86400
    out = []
    for sid, title, model, started, count in _rows(source):
        if started <= since or not title:
            continue
        out.append(
            {
                "at": _iso(ts=started),
                "topic": "session",
                "value": str(title)[:120],
                "source": "session:" + sid[:12],
                "reason": f"chat session, model {model}, {count} messages",
            }
        )
    out.sort(key=lambda e: e["at"])
    return out


def _snapshot_value(notes, limit=PREVIEW_CHARS):
    preview = " ".join(" ".join(notes).split())[:limit]
    return f"{len(notes)} notes: {preview}" if preview else f"{len(notes)} notes"


def memory_events(notes, backups=None, sep=core.NOTES_SEP):
    """Dated ``memory-snapshot`` events from a notes file and its dated backups."""
    path = Path(notes)
    out = []
    pattern = backups or str(path) + ".bak*"
    for f in sorted(glob.glob(pattern)):
        name = os.path.basename(f)
        m = re.search(re.escape(path.name) + BACKUP_RE, name)
        if m:
            day = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
            clock = f"{m.group(4)}:{m.group(5)}:{m.group(6)}" if m.group(4) else SNAP_AT
        else:
            day = dt.date.fromtimestamp(os.path.getmtime(f)).isoformat()
            clock = SNAP_AT
        entries = core.split_notes(Path(f).read_text(encoding="utf-8"), sep)
        out.append(
            {
                "at": _iso(day=day, clock=clock),
                "topic": "memory-snapshot",
                "value": _snapshot_value(entries),
                "source": "backup:" + name,
                "reason": f"notes backup on {day}",
            }
        )
    current = core.split_notes(path.read_text(encoding="utf-8"), sep)
    out.append(
        {
            "at": _iso(day=dt.date.today().isoformat()),
            "topic": "memory-snapshot",
            "value": _snapshot_value(current),
            "source": "current",
            "reason": "current notes file",
        }
    )
    out.sort(key=lambda e: e["at"])
    return out


def events(sessions=None, notes=None, days=7, sep=core.NOTES_SEP):
    """All ledger events from the given session and notes sources (either may be None)."""
    out = []
    if sessions is not None:
        out.extend(session_events(sessions, days))
    if notes is not None:
        out.extend(memory_events(notes, sep=sep))
    return sorted(out, key=lambda e: e["at"])


def export(out, profile, *, sessions=None, notes=None, self_dir=None, days=7, at=None, origin="notes"):
    """Build an AgentCore bundle from a profile plus optional ledger sources."""
    entries, raw = [], None
    if notes is not None:
        raw = Path(notes).read_text(encoding="utf-8")
        entries = core.split_notes(raw)
    extra = events(sessions=sessions, notes=notes, days=days)
    return core.export(out, profile, notes=entries, notes_text=raw, self_dir=self_dir, extra=extra, at=at, origin=origin)


def context(bundle, question, limit=16, stream_topics=None):
    """Selective dated retrieval as a role-tagged evidence packet (agentsave.evidence)."""
    from . import evidence

    pkt = evidence.packet(bundle_events(bundle), question, limit=limit, stream_topics=stream_topics or evidence.STREAM_TOPICS)
    return evidence.render(pkt)


def bundle_events(bundle):
    pins = json.loads((Path(bundle) / "pins.json").read_text())
    from . import pages

    return pages.open_packed(Path(bundle) / "history.aseg", "main", expected=pins["revision"]).restore()["events"]


def view(bundle, out, drop=()):
    """Disconnect: new bundle without events whose source starts with any prefix in drop."""
    ev = [e for e in bundle_events(bundle) if not any(str(e.get("source", "")).startswith(p) for p in drop)]
    return core.rebuild(bundle, out, ev)


def fuse(bundle, out, session, sessions_db=None):
    """Writeback: append one real session as a dated event, resealed. No-op if already present."""
    if not sessions_db:
        raise ValueError("sessions_db is required")
    db = sqlite3.connect(f"file:{Path(sessions_db)}?mode=ro", uri=True)
    try:
        row = db.execute(
            "select id,title,model,started_at,message_count from sessions where id like ? order by started_at desc limit 1",
            (session + "%",),
        ).fetchone()
        if not row:
            raise ValueError(f"session not found: {session}")
        sid, title, model, started, n = row
        src = "session:" + sid[:12]
        ev = bundle_events(bundle)
        if any(e.get("source") == src for e in ev):
            return {"fused": False, "reason": "already in bundle", "source": src}
        tail = ""
        try:
            m = db.execute(
                "select role, content from messages where session_id=? and role='user' and length(content)>20 order by rowid desc limit 1",
                (sid,),
            ).fetchone()
            if m:
                tail = " | last user: " + re.sub(r"\s+", " ", (m[1] or ""))[:100]
        except (sqlite3.Error, ValueError):
            tail = ""
    finally:
        db.close()
    ev.append(
        {
            "at": _iso(ts=started),
            "topic": "session",
            "value": (title or "(untitled)")[:120],
            "source": src,
            "reason": f"fused session, model {model}, {n} messages{tail}",
        }
    )
    pins = core.rebuild(bundle, out, ev)
    return {"fused": True, "source": src, "events": pins["events"], "revision": pins["revision"]}

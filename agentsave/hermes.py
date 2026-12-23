"""Hermes agent home adapter for AgentCore bundles and dated ledgers.

Reads the layout a Hermes home uses: identities under ``personalities:`` in
``config.yaml``, notes in ``memories/MEMORY.md`` (entries separated by ``§``),
optional ``self/*`` files and chat sessions in ``state.db``.  Identity always
comes from the caller (``--profile`` or ``--personality``/``--name``/
``--owner``); this adapter holds no persona of its own.
"""

import os
import re
from pathlib import Path

from . import core, life


def _personalities(text):
    out = {}
    block = False
    for line in text.splitlines():
        if re.match(r"^personalities\s*:\s*$", line):
            block = True
            continue
        if not block:
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[:1].isspace():
            block = False
            continue
        m = re.match(r"^\s+([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
            q = val[0]
            val = val[1:-1].replace(q + q, q)
        out[key] = val
    return out


def persona(home, personality):
    """The persona text for one ``personalities:`` key in ``<home>/config.yaml``."""
    home = Path(home)
    path = home / "config.yaml"
    if not path.is_file():
        raise ValueError(f"no config.yaml in {home}")
    entries = _personalities(path.read_text(encoding="utf-8"))
    if not personality or not entries.get(personality, "").strip():
        raise ValueError(f"personality {personality!r} not found in {path}")
    return entries.get(personality, "")


def profile(home, personality=None, name=None, owner=None):
    """Build an AgentCore identity from a Hermes home. Name and owner must be given."""
    if not personality:
        raise ValueError("pass --personality NAME for a Hermes home")
    pers = persona(home, personality)
    if not name:
        raise ValueError("pass --name (or a --profile JSON) for a Hermes home")
    if not owner:
        raise ValueError("pass --owner (or a --profile JSON) for a Hermes home")
    return core.check_profile({"name": name, "owner": owner, "persona": pers})


def notes(home, sep=core.NOTES_SEP):
    """Return (entries, raw text) for ``<home>/memories/MEMORY.md``."""
    raw = (Path(home) / "memories/MEMORY.md").read_text(encoding="utf-8")
    return core.split_notes(raw, sep), raw


def self_dir(home):
    """``<home>/self`` when it contains files, else None."""
    d = Path(home) / "self"
    return d if d.is_dir() and any(p.is_file() for p in d.iterdir()) else None


def home_dir(default=None):
    """Resolve a Hermes home from ``default``, ``HERMES_HOME`` or ``~/.hermes``."""
    return Path(default or os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def export(out, home, personality=None, *, profile_path=None, name=None, owner=None, days=0, at=None):
    """Build an AgentCore bundle from a Hermes home.

    Identity comes from ``profile_path`` (with ``name``/``owner`` overrides) or
    from ``personality`` plus explicit ``name`` and ``owner``.  Notes and self
    files are imported; memory snapshots are always led into the dated history,
    and sessions from the last ``days`` days when ``days`` > 0.
    """
    home = Path(home)
    if profile_path:
        ident = core.load_profile(profile_path)
        if name:
            ident["name"] = core.check_profile({**ident, "name": name})["name"]
        if owner:
            ident["owner"] = core.check_profile({**ident, "owner": owner})["owner"]
    else:
        ident = profile(home, personality, name=name, owner=owner)
    entries, raw = notes(home)
    sessions = home / "state.db" if days else None
    extra = life.events(sessions=sessions, notes=home / "memories/MEMORY.md", days=days or 7)
    return core.export(out, ident, notes=entries, notes_text=raw, self_dir=self_dir(home), extra=extra, at=at, origin="Hermes memory notes")


def fuse(bundle, out, session, home=None):
    """Append one Hermes session as a dated event (thin wrapper over life.fuse)."""
    return life.fuse(bundle, out, session, home_dir(home) / "state.db")

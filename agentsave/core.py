"""AgentCore/1 bundle: one folder carrying identity, memory notes, dated history and pins.

The bundle is profile-driven: identity is a small mapping ``{name, owner, persona}``
from a JSON file or flags, notes are entries separated by ``§`` (or any separator
you pass), and ``self/`` holds optional files copied verbatim.  Everything about
a particular agent comes from the profile, never from constants in this module.
"""

import hashlib
import json
import shutil
import time
from pathlib import Path

from . import lineage, pages
from .segments import Segments

FORMAT = "AgentCore/1"
NOTES_SEP = "§"
PROFILE_FIELDS = ("name", "owner", "persona")
SUMMARY_TOPICS = ("name", "owner", "persona")


def _digest(b):
    return hashlib.sha256(b).hexdigest()


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _nonblank(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"profile {field} must be nonblank text")
    return value.strip()


def check_profile(profile):
    """Validate an identity mapping: name, owner and persona must be nonblank text."""
    if not isinstance(profile, dict):
        raise TypeError("profile must be a mapping with name, owner, persona")
    return {k: _nonblank(profile.get(k), k) for k in PROFILE_FIELDS}


def load_profile(path):
    """Read and validate a profile JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return check_profile(data)


def split_notes(text, sep=NOTES_SEP):
    """Split note text on the separator; each entry becomes one line."""
    return [p.strip().replace("\n", " ") for p in text.split(sep) if p.strip()]


def _events(profile, notes, at, origin):
    out = [
        {"at": at, "topic": "name", "value": profile["name"], "source": "bootstrap", "reason": "identity card"},
        {"at": at, "topic": "owner", "value": profile["owner"], "source": "bootstrap", "reason": "identity card"},
        {"at": at, "topic": "persona", "value": profile["persona"], "source": "bootstrap", "reason": "profile persona"},
    ]
    for i, n in enumerate(notes, 1):
        out.append(
            {
                "at": at,
                "topic": f"memory-note-{i:02d}",
                "value": n,
                "source": "memory-notes",
                "reason": f"imported from {origin}",
            }
        )
    return out


def export(out, profile, *, notes=(), notes_text=None, self_dir=None, extra=None, at=None, origin="notes", tail_text=None):
    """Write a new bundle from a profile, optional notes, optional self files and extra events."""
    out = Path(out)
    prof = check_profile(profile)
    clean = [n for n in (str(x).strip().replace("\n", " ") for x in notes) if n]
    at = at or _now()
    if out.exists():
        raise FileExistsError(out)
    out.mkdir(parents=True)
    (out / "self").mkdir()
    if self_dir is not None:
        self_dir = Path(self_dir)
        for p in sorted(self_dir.iterdir()):
            if p.is_file():
                shutil.copyfile(p, out / "self" / p.name)
    text = notes_text if notes_text is not None else "\n§\n".join(clean)
    (out / "memory-notes.md").write_text(text, encoding="utf-8")
    if tail_text is not None and str(tail_text).strip():
        (out / "tail.txt").write_text(str(tail_text).strip() + "\n", encoding="utf-8")
    (out / "identity.json").write_text(json.dumps(prof, indent=1, sort_keys=True))
    ev = _events(prof, clean, at, origin) + list(extra or [])
    policy = {"format": "AgentPolicy/1", "current": "P1", "versions": {}, "history": []}
    (out / "policy.json").write_text(json.dumps(policy, indent=1, sort_keys=True))
    return _write_history(out, ev, prof["name"])


def _identity_name(bundle: Path, default="AgentCore"):
    p = bundle / "identity.json"
    if p.exists():
        ident = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(ident.get("name"), str) and ident["name"].strip():
            return ident["name"].strip()
    return default


def _write_history(out: Path, ev, identity="AgentCore"):
    ev = sorted(ev, key=lambda e: e["at"])
    root, index = out / "history.aseg", out / "history.alink"
    for f in (root, index, out / "pins.json", out / "manifest.json"):
        if f.is_dir():
            shutil.rmtree(f)
        elif f.exists():
            f.unlink()
    t = Segments.create(root, {"identity": identity, "working": "", "tasks": [], "events": ev[:1]})
    byday = {}
    for e in ev[1:]:
        byday.setdefault(e["at"][:10], []).append(e)
    for day in sorted(byday):
        t = t.record({"events": byday[day]})
    pages.pack(root, "main", expected=t.revision)
    pin = lineage.build(root, "main", index, expected=t.revision)
    view = pages.open_packed(root, "main", expected=t.revision)
    assert view.restore()["events"] == ev
    pins = {"format": FORMAT, "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "checkpoint": view.checkpoint, "revision": t.revision, "index_pin": pin, "events": len(ev)}
    (out / "pins.json").write_text(json.dumps(pins, indent=1, sort_keys=True))
    manifest = {}
    for p in sorted(out.rglob("*")):
        if p.is_file() and p.name != "manifest.json":
            manifest[str(p.relative_to(out))] = _digest(p.read_bytes())
    (out / "manifest.json").write_text(json.dumps({"format": FORMAT, "files": manifest}, indent=1, sort_keys=True))
    return pins


def rebuild(src: Path, out: Path, events):
    """New bundle from an existing one with a different event list (fuse/view)."""
    src, out = Path(src), Path(out)
    if out.exists():
        raise FileExistsError(out)
    identity = _identity_name(src)
    shutil.copytree(src, out)
    return _write_history(out, list(events), identity)


def verify(bundle: Path):
    bundle = Path(bundle)
    m = json.loads((bundle / "manifest.json").read_text())
    assert m["format"] == FORMAT
    for rel, want in m["files"].items():
        assert _digest((bundle / rel).read_bytes()) == want, rel
    pins = json.loads((bundle / "pins.json").read_text())
    view = pages.open_packed(bundle / "history.aseg", "main", expected=pins["revision"])
    assert view.checkpoint == pins["checkpoint"]
    tip = lineage.trace(bundle / "history.aseg", "main", bundle / "history.alink", row=1, expected=pins["revision"], index_pin=pins["index_pin"])
    assert tip["archive"] == "not_checked" and tip["history"]
    state = view.restore()
    assert len(state["events"]) == pins["events"]
    ident_file = bundle / "identity.json"
    if ident_file.exists():
        name = json.loads(ident_file.read_text(encoding="utf-8")).get("name")
        assert any(e["topic"] == "name" and e["value"] == name for e in state["events"])
    summary = {e["topic"]: e["value"][:60] for e in state["events"] if e["topic"] in SUMMARY_TOPICS}
    return {"checkpoint": pins["checkpoint"], "events": pins["events"], "revision": pins["revision"], "summary": summary}


def restore(bundle: Path, dest: Path):
    dest = Path(dest)
    if dest.exists():
        raise FileExistsError(dest)
    shutil.copytree(bundle, dest)
    return verify(dest)


def trace(bundle: Path, row: int):
    bundle = Path(bundle)
    pins = json.loads((bundle / "pins.json").read_text())
    return lineage.trace(bundle / "history.aseg", "main", bundle / "history.alink", row=row, expected=pins["revision"], index_pin=pins["index_pin"])


def reseal(bundle: Path):
    bundle = Path(bundle)
    manifest = {}
    for p in sorted(bundle.rglob("*")):
        if p.is_file() and p.name not in ("manifest.json",) and not p.name.startswith("policy.json.tmp"):
            manifest[str(p.relative_to(bundle))] = _digest(p.read_bytes())
    (bundle / "manifest.json").write_text(json.dumps({"format": FORMAT, "files": manifest}, indent=1, sort_keys=True))


def accept(bundle: Path, version: str, text: str, base: str = "P1"):
    """Two-step dated policy revision: pending -> accepted (or cancel)."""
    bundle = Path(bundle)
    pol = json.loads((bundle / "policy.json").read_text())
    if base not in pol["versions"] and base != "P1":
        raise ValueError("unknown base")
    pending = {"id": version, "base": base, "text": text, "digest": _digest(text.encode()), "state": "pending"}
    (bundle / "policy.pending").write_text(json.dumps(pending, indent=1, sort_keys=True))
    reseal(bundle)
    return pending


def settle(bundle: Path, ok: bool = True):
    bundle = Path(bundle)
    pend = json.loads((bundle / "policy.pending").read_text())
    pol = json.loads((bundle / "policy.json").read_text())
    if pend["state"] != "pending":
        raise ValueError("not pending")
    pol["history"].append({"id": pend["id"], "base": pend["base"], "digest": pend["digest"], "accepted": bool(ok)})
    if ok:
        pol["versions"][pend["id"]] = {"text": pend["text"], "digest": pend["digest"]}
        pol["current"] = pend["id"]
    (bundle / "policy.json.tmp").write_text(json.dumps(pol, indent=1, sort_keys=True) + "\n")
    (bundle / "policy.json").write_bytes((bundle / "policy.json.tmp").read_bytes())
    (bundle / "policy.pending").unlink()
    reseal(bundle)
    return pol["current"]


def _export_inputs(args):
    identity = None
    if args.profile:
        identity = load_profile(args.profile)
    if args.name:
        identity = dict(identity or {"owner": None, "persona": None})
        identity["name"] = _nonblank(args.name, "name")
    if args.owner:
        identity = dict(identity or {"name": None, "persona": None})
        identity["owner"] = _nonblank(args.owner, "owner")
    notes_list, notes_text, self_dir, extra, origin = [], None, args.self_dir, [], "notes"
    if args.notes:
        raw = Path(args.notes).read_text(encoding="utf-8")
        notes_list, notes_text = split_notes(raw), raw
    if args.from_hermes:
        from . import hermes, life

        home = Path(args.from_hermes)
        if identity is None:
            identity = hermes.profile(home, args.personality, name=None, owner=None)
        elif not identity.get("persona"):
            identity["persona"] = hermes.persona(home, args.personality)
        if not args.notes:
            notes_list, notes_text = hermes.notes(home)
        if not args.self_dir:
            self_dir = hermes.self_dir(home)
        sessions = home / "state.db" if args.days else None
        extra = life.events(sessions=sessions, notes=home / "memories/MEMORY.md", days=args.days or 7)
        origin = "Hermes memory notes"
    return check_profile(identity), notes_list, notes_text, self_dir, extra, origin


def register(commands):
    p = commands.add_parser("core", help="portable AgentCore bundle: identity, notes, dated history")
    sub = p.add_subparsers(dest="core_command", required=True)
    e = sub.add_parser("export", help="build a bundle from a profile JSON or a Hermes home")
    e.add_argument("--out", required=True)
    e.add_argument("--profile", help="profile JSON with name, owner and persona")
    e.add_argument("--notes", help="notes file; entries separated by §")
    e.add_argument("--self", dest="self_dir", help="directory copied into self/")
    e.add_argument("--tail-file", help="optional text file copied to tail.txt; the bridge uses it as the closing instruction line")
    e.add_argument("--from-hermes", help="Hermes home to import notes, self files and sessions from")
    e.add_argument("--personality", help="personalities key in <home>/config.yaml")
    e.add_argument("--name", help="override the profile name")
    e.add_argument("--owner", help="override the profile owner")
    e.add_argument("--days", type=int, default=0, help="also import sessions from the last N days (Hermes)")
    e.add_argument("--at", help="UTC timestamp for bootstrap events, default now")
    v = sub.add_parser("verify")
    v.add_argument("bundle")
    r = sub.add_parser("restore")
    r.add_argument("bundle")
    r.add_argument("dest")
    t = sub.add_parser("trace")
    t.add_argument("bundle")
    t.add_argument("row", type=int)
    a = sub.add_parser("accept")
    a.add_argument("bundle")
    a.add_argument("version")
    a.add_argument("--text", required=True)
    a.add_argument("--base", default="P1")
    s = sub.add_parser("settle")
    s.add_argument("bundle")
    s.add_argument("--cancel", action="store_true")
    return p


def dispatch(args):
    cmd = args.core_command
    if cmd == "export":
        profile, notes_list, notes_text, self_dir, extra, origin = _export_inputs(args)
        tail_text = Path(args.tail_file).read_text(encoding="utf-8") if args.tail_file else None
        return export(args.out, profile, notes=notes_list, notes_text=notes_text, self_dir=self_dir, extra=extra, at=args.at, origin=origin, tail_text=tail_text)
    if cmd == "verify":
        return verify(args.bundle)
    if cmd == "restore":
        return restore(args.bundle, args.dest)
    if cmd == "trace":
        return [[x["row"], x["event"]["topic"], x["event"]["value"][:70]] for x in trace(args.bundle, args.row)["history"]]
    if cmd == "accept":
        return accept(args.bundle, args.version, args.text, args.base)
    if cmd == "settle":
        return settle(args.bundle, not args.cancel)
    raise ValueError("unknown core command")

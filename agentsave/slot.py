"""World-model save slot: buffered beats, content-addressed anchors, model pin, context, roll + gc.

One beat is a short action chunk: the input string (+ the sampler seed the diffusion step used) goes
in as an `input` event with `reason="seed:<seed>"`; an optional VLA/state reading is `world.pos`.
`anchor(frame_bytes)` hashes the real frame bytes, stores `<slot>.blobs/<ref>` and writes
`frame.anchor = fr:<ref>`. `flush`/`scene` = one checkpoint; a `model` event pins name + weights
digest + sampler cfg before the first beat; `warm()`/`context()` = the resume packet; `roll()` = next
chapter file (chapters.json) when the ~2 h cap approaches; `gc()` = drop unreferenced blobs.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from . import schema
from .timeline import Timeline

BLOCK = re.compile(r"[^\x20-\x7e]")
REF16 = re.compile(r"^[0-9a-f]{16}$")
DIGEST = re.compile(r"^sha256:[0-9a-f]{8,64}$")
NAMES = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")


def _str(value, name: str, limit: int = 256) -> str:
    if type(value) is not str or not 0 < len(value) <= limit or not value.strip() or BLOCK.search(value):
        raise ValueError(f"{name} must be a nonblank printable string up to {limit} chars")
    return value


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _model(model) -> dict | None:
    """Validate/normalize a model pin: {name, digest: sha256:hex8..64, sampler: {...}}."""
    if model is None:
        return None
    keys = set(model) if type(model) is dict else set()
    if type(model) is not dict or not {"name", "digest"} <= keys or keys - {"name", "digest", "sampler"}:
        raise ValueError("model needs {name, digest[, sampler]}")
    name = _str(model["name"], "model.name", 64)
    if not NAMES.match(name):
        raise ValueError("model.name: letters/digits/._- only")
    digest = model["digest"]
    if type(digest) is not str or not DIGEST.match(digest):
        raise ValueError("model.digest must be sha256:<8-64 hex>")
    sampler = model.get("sampler", {})
    if type(sampler) is not dict or len(sampler) > 16:
        raise ValueError("model.sampler must be a dict of <=16 scalars")
    for k, v in sampler.items():
        if type(k) is not str or not NAMES.match(k) or type(v) not in (str, int, float, bool, type(None)):
            raise ValueError("model.sampler values must be scalars")
    return {"name": name, "digest": digest, "sampler": dict(sampler)}


def _model_event(model: dict, at: str) -> dict:
    reason = _canon({"digest": model["digest"], "sampler": model["sampler"]})
    if len(reason) > 4000:
        raise ValueError("model.sampler too large")
    return {"at": at, "topic": "model", "value": model["name"], "source": "config", "reason": reason}


def _parse_model(event: dict) -> dict:
    body = json.loads(event["reason"])
    return {"name": event["value"], "digest": body["digest"], "sampler": body.get("sampler", {})}


class Slot:
    """A timeline that speaks beats/anchors/model/context. Every edit returns self."""

    def __init__(self, timeline: Timeline, path: str | os.PathLike, blobs=None):
        self.timeline = timeline
        self.path = Path(path)
        self.blobs = Path(blobs) if blobs is not None else Path(str(self.path) + ".blobs")
        self._pending: list[dict] = []
        self._at: str | None = None
        self._model: dict | None = None
        self._model_logged = False
        self._load_model()

    # ── open / create ──────────────────────────────────────────────────────────
    @classmethod
    def create(cls, path, *, identity: str = "world", working: str = "spawn", tasks=(), model=None, blobs=None) -> Slot:
        path = str(path)
        if Path(path).exists():
            raise FileExistsError(path)
        state = {"identity": identity, "working": working, "tasks": list(tasks), "events": []}
        tl = Timeline.create(path, state).snapshot("spawn")
        s = cls(tl, path, blobs=blobs)
        s._model = _model(model)
        return s

    @classmethod
    def open(cls, path, *, expected: str | None = None, expect_model: str | None = None, blobs=None) -> Slot:
        s = cls(Timeline.open(str(path), expected=expected), path, blobs=blobs)
        if expect_model is not None:
            got = s.model()
            if got is None:
                raise ValueError("slot has no model pin")
            want = expect_model.lower()
            if want not in (got["digest"], got["name"]):
                raise ValueError(f"model mismatch: slot is {got['name']} {got['digest']}, expected {expect_model}")
        return s

    @classmethod
    def open_latest(cls, root, *, expect_model: str | None = None) -> Slot:
        """Open the last chapter listed in <root>/chapters.json (falls back to <root>/slot.atime)."""
        root = Path(root)
        manifest = chapters(root)
        if manifest["chapters"]:
            last = manifest["chapters"][-1]
            return cls.open(root / last["file"], expect_model=expect_model, blobs=root / manifest.get("blobs", "blobs"))
        return cls.open(root / "slot.atime", expect_model=expect_model)

    def _load_model(self) -> None:
        for e in reversed(self.timeline.restore(full=True)["events"]):
            if e["topic"] == "model":
                self._model = _parse_model(e)
                self._model_logged = True
                return

    def set_model(self, model) -> Slot:
        """Pin before the first beat; a different model on an already pinned slot is refused."""
        norm = _model(model)
        if self._model_logged_or_pending():
            if self.model() != norm:
                raise ValueError("model already pinned")
            return self
        if self._model is not None and norm is not None and self._model != norm:
            raise ValueError("model already pinned")
        if self._model is None:
            self._model = norm
        return self

    def _model_logged_or_pending(self) -> bool:
        return self._model_logged or any(e["topic"] == "model" for e in self._pending)

    def model(self) -> dict | None:
        for e in reversed(self._pending):
            if e["topic"] == "model":
                return _parse_model(e)
        for e in reversed(self.timeline.restore(full=True)["events"]):
            if e["topic"] == "model":
                return _parse_model(e)
        return None

    def _pin_model(self, at: str) -> None:
        if self._model is not None and not self._model_logged_or_pending():
            self._pending.append(_model_event(self._model, at))
            self._model_logged = True

    # ── recording ──────────────────────────────────────────────────────────────
    def _check_at(self, at: str | None) -> str:
        if at is None:
            if self._at is None:
                raise ValueError("first beat needs `at` (UTC YYYY-MM-DDTHH:MM:SSZ)")
            return self._at
        schema.timestamp(at)
        if self._at is not None and at < self._at:
            raise ValueError("beat time cannot go backwards")
        self._at = at
        return at

    def beat(self, actions: str, seed: str, *, at: str | None = None, pos: str | None = None,
             extra=()) -> Slot:
        """Buffer one chunk: model pin (once), input (+seed), optional pos/extra (topic, value, source, reason)."""
        at = self._check_at(at)
        self._pin_model(at)
        seed = _str(seed, "seed", 64)
        actions = _str(actions, "actions", 4096)
        reason = f"seed:{seed}"
        self._pending.append({"at": at, "topic": "input", "value": actions, "source": "player", "reason": reason})
        if pos is not None:
            self._pending.append({"at": at, "topic": "world.pos", "value": _str(pos, "pos"), "source": "vla", "reason": reason})
        for item in extra:
            topic, value, source, why = item
            self._pending.append({"at": at, "topic": _str(topic, "topic", 64), "value": _str(value, "value", 4096),
                                  "source": _str(source, "source", 64), "reason": _str(why, "reason", 4096)})
        return self

    def _store_blob(self, ref: str, frame: bytes) -> None:
        self.blobs.mkdir(parents=True, exist_ok=True)
        target = self.blobs / ref
        try:
            with open(target, "xb") as f:
                f.write(frame)
        except FileExistsError:
            if hashlib.sha256(target.read_bytes()).hexdigest()[:16] != ref:
                raise ValueError("blob content does not match its ref") from None

    def anchor(self, frame: bytes, *, at: str | None = None) -> str:
        """Store the frame blob (content-addressed) and buffer a frame.anchor event; returns `fr:<ref>`."""
        if type(frame) is not bytes or not frame:
            raise ValueError("frame must be nonempty bytes")
        ref = hashlib.sha256(frame).hexdigest()[:16]
        at = self._check_at(at)
        self._pin_model(at)
        self._store_blob(ref, frame)
        self._pending.append({"at": at, "topic": "frame.anchor", "value": f"fr:{ref}", "source": "render",
                              "reason": f"{len(frame)}B"})
        return f"fr:{ref}"

    def blob(self, ref: str) -> bytes:
        """Read an anchor blob; `ref` is `fr:<hex>` or bare hex."""
        ref = ref.removeprefix("fr:")
        if not REF16.match(ref):
            raise ValueError("invalid ref")
        return (self.blobs / ref).read_bytes()

    def flush(self, *, working: str | None = None, snapshot: str | None = None) -> Slot:
        """One timeline checkpoint from the buffer (+optional working note/label). Pending is kept on error."""
        update: dict = {}
        if self._pending:
            update["events"] = list(self._pending)
        if working is not None:
            update["working"] = _str(working, "working", 4096)
        if update:
            self.timeline = self.timeline.record(update)
            self._pending.clear()
        if snapshot is not None:
            self.timeline = self.timeline.snapshot(snapshot)
        return self

    def scene(self, name: str | None = None, *, working: str | None = None) -> Slot:
        """Close a scene: flush and optionally label it in the same call."""
        return self.flush(working=working, snapshot=name)

    def branch_from(self, ref: str, name: str) -> Slot:
        """Rewind to a label/branch/checkpoint and continue on a new branch."""
        self.flush()
        self.timeline = self.timeline.rollback(ref).branch(name)
        self._at = None  # new branch: the next beat must state its own time
        return self

    def switch(self, name: str) -> Slot:
        self.flush()
        self.timeline = self.timeline.switch(name)
        self._at = None
        return self

    # ── reading ────────────────────────────────────────────────────────────────
    @property
    def revision(self) -> str:
        return self.timeline.revision

    @property
    def pin(self) -> str:
        return self.timeline.status()["id"]

    def _events(self) -> list[dict]:
        return self.timeline.restore(full=True)["events"] + self._pending

    def summary(self) -> dict:
        state = self.timeline.restore()
        return {"id": state["id"], "working": state["working"], "pos": state["summary"].get("world.pos"),
                "anchor": state["summary"].get("frame.anchor"), "events": state["event_count"],
                "model": self.model()}

    def export(self, path) -> str:
        return self.timeline.export(str(path))

    def _slice(self, events: list[dict], k: int):
        anchors = [[e["at"], e["value"]] for e in events if e["topic"] == "frame.anchor"][-k:]
        floor = anchors[0][0] if anchors else ""
        tail = [[e["at"], e["topic"], e["value"], e["reason"]] for e in events
                if e["topic"] in ("input", "world.pos") and e["at"] >= floor]
        return anchors, floor, tail

    def warm(self, k: int = 8, budget: int | None = None) -> bytes:
        """Packet to re-seed a rolling context: model pin + last k anchors + tail actions since the first.

        Deterministic canonical JSON + LF. With `budget` it drops oldest tail lines, then oldest
        anchors, never the newest anchor/pos; if even that does not fit it raises.
        """
        if type(k) is not int or not 1 <= k <= 256:
            raise ValueError("k must be 1..256")
        events = self._events()
        anchors, _, tail = self._slice(events, k)
        pos = next((e["value"] for e in reversed(events) if e["topic"] == "world.pos"), None)
        state = self.timeline.restore()
        doc = {"v": "worldmodel/warm-1", "identity": state["identity"], "working": state["working"], "pos": pos,
               "model": self.model(), "anchors": [list(a) for a in anchors], "tail": [list(t) for t in tail]}
        return self._fit(doc, budget)

    def context(self, k: int = 8) -> dict:
        """Structured resume view: what a worker feeds the model before stepping again."""
        if type(k) is not int or not 1 <= k <= 256:
            raise ValueError("k must be 1..256")
        events = self._events()
        anchors, floor, tail = self._slice(events, k)
        actions = [[e["at"], e["value"], e["reason"][5:]] for e in events
                   if e["topic"] == "input" and e["at"] >= floor and e["reason"].startswith("seed:")]
        pos_trail = [[e["at"], e["value"]] for e in events if e["topic"] == "world.pos" and e["at"] >= floor]
        state = self.timeline.restore()
        return {"v": "worldmodel/ctx-1", "identity": state["identity"], "working": state["working"],
                "model": self.model(), "pos": pos_trail[-1][1] if pos_trail else None,
                "frames": [list(a) for a in anchors], "actions": actions, "pos_trail": pos_trail,
                "tail": [list(t) for t in tail], "t0": floor, "t1": events[-1]["at"] if events else None}

    @staticmethod
    def _fit(doc: dict, budget: int | None) -> bytes:
        doc = json.loads(json.dumps(doc))
        raw = (_canon(doc) + "\n").encode()
        if budget is None:
            return raw
        if type(budget) is not int or budget < 64:
            raise ValueError("budget must be an int >= 64")
        while len(raw) > budget:
            if doc["tail"]:
                doc["tail"].pop(0)
            elif len(doc["anchors"]) > 1:
                doc["anchors"].pop(0)
            else:
                raise ValueError("budget too small for one anchor and position")
            raw = (_canon(doc) + "\n").encode()
        return raw

    # ── roll (chapter split) ───────────────────────────────────────────────────
    def roll(self, new_path=None, *, k: int = 8) -> Slot:
        """Freeze this file as its chapter and continue in the next chapter file.

        Writes <root>/chapters.json and a new `chNN.atime` seeded from context(k) (model pin, last k
        anchors by ref, a `chapter.start` event, tail actions), sharing this blobs dir.
        """
        self.flush()
        root = self.path.parent
        events = self._events()
        if not events:
            raise ValueError("nothing to roll yet")
        manifest = chapters(root)
        entries = manifest["chapters"]
        files = [e["file"] for e in entries]
        if self.path.name in files and files[-1] != self.path.name:
            raise ValueError("not the latest chapter; open it with open_latest")
        if files and files[-1] == self.path.name:
            prev_n, prev_pin = entries[-1]["n"], entries[-1]["pin"]
        else:
            entry = self._chapter_entry(len(entries) + 1, self.path.name)
            entries.append(entry)
            prev_n, prev_pin = entry["n"], entry["pin"]
        file = Path(new_path).name if new_path is not None else f"ch{len(entries) + 1:02d}.atime"
        target = Path(new_path) if new_path is not None else root / file
        if target.exists():
            raise FileExistsError(str(target))
        ctx = self.context(k)
        new = Slot.create(target, identity=ctx["identity"], working=ctx["working"], model=ctx["model"], blobs=self.blobs)
        new._resume(ctx, origin={"file": self.path.name, "pin": prev_pin, "n": prev_n})
        entry = new._chapter_entry(len(entries) + 1, Path(file).name)
        entry["prev"] = prev_n
        entries.append(entry)
        manifest["blobs"] = self.blobs.name if self.blobs.parent == root else str(self.blobs)
        _write_manifest(root, manifest)
        return new

    def _chapter_entry(self, n: int, file: str) -> dict:
        st = self.timeline.status()
        events = self._events()
        model = self.model()
        return {"n": n, "file": file, "pin": st["id"], "model_digest": model["digest"] if model else None,
                "first_at": events[0]["at"] if events else None, "last_at": events[-1]["at"] if events else None,
                "events": len(events), "anchors": sum(1 for e in events if e["topic"] == "frame.anchor")}

    def _resume(self, ctx: dict, *, origin: dict) -> None:
        t_last = ctx["t1"]
        if t_last is None:
            raise ValueError("context has no events to resume from")
        self._model = ctx["model"]
        self._pin_model(ctx["t0"] or t_last)
        rows = []
        for at, ref in ctx["frames"]:
            path = self.blobs / ref[3:]
            if not path.exists():
                raise ValueError(f"missing blob {ref} for resume")
            rows.append({"at": at, "topic": "frame.anchor", "value": ref, "source": "resume",
                         "reason": f"{path.stat().st_size}B"})
        for at, topic, value, reason in ctx["tail"]:
            rows.append({"at": at, "topic": topic, "value": value,
                         "source": "player" if topic == "input" else "vla", "reason": reason})
        rows.sort(key=lambda e: e["at"])  # anchors before their chunk's input/pos; one pass, time-ordered
        self._pending.extend(rows)
        self._pending.append({"at": t_last, "topic": "chapter.start", "value": origin["file"], "source": "config",
                              "reason": _canon({"pin": origin["pin"], "n": origin["n"], "frames": len(ctx["frames"]),
                                                "tail": len(ctx["tail"])})})
        self._at = t_last
        self.flush(working=f"resumed from {origin['file']} ({origin['pin'][:12]})")

    def gc(self, *, aggressive: bool = False, dry_run: bool = False) -> dict:
        """Delete blobs no event references. aggressive=True: active branch only (drops alt-branch anchors)."""
        self.flush()
        st = self.timeline.status()
        names = [st["branch"]] if aggressive else list(st["branches"])
        refs: set[str] = set()
        for name in names:
            refs |= {e["value"][3:] for e in self.timeline.restore(name, full=True)["events"] if e["topic"] == "frame.anchor"}
        kept, removed, freed = 0, [], 0
        if self.blobs.is_dir():
            for p in sorted(self.blobs.iterdir()):
                if not p.is_file() or not REF16.match(p.name):
                    continue
                if p.name in refs:
                    kept += 1
                    continue
                freed += p.stat().st_size
                if not dry_run:
                    p.unlink()
                removed.append(p.name)
        return {"kept": kept, "removed": removed, "bytes": freed, "dry_run": dry_run, "aggressive": aggressive}


def chapters(root) -> dict:
    """Read <root>/chapters.json (empty manifest if absent)."""
    f = Path(root) / "chapters.json"
    if not f.exists():
        return {"v": "chapters/1", "chapters": []}
    doc = json.loads(f.read_text())
    if doc.get("v") != "chapters/1" or type(doc.get("chapters")) is not list:
        raise ValueError("not a chapters/1 manifest")
    return doc


def _write_manifest(root: Path, manifest: dict) -> None:
    import tempfile

    root = Path(root)
    fd, tmp = tempfile.mkstemp(dir=root, prefix=".agentsave-chapters-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(_canon(manifest) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, root / "chapters.json")
    except BaseException:
        os.unlink(tmp)
        raise

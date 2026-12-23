"""Opt-in linked deltas. A named head is mutable; accepted revisions live elsewhere."""

import copy
import fcntl
import os
import re
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from . import schema, store
from ._graph import MAX_NODES


def _path(path):
    p = Path(path).absolute()
    if p.resolve() != p or ".." in p.parts:
        raise ValueError("use a direct path")
    return p


def _head(root, name):
    if not isinstance(name, str) or not re.fullmatch(
        r"[A-Za-z][A-Za-z0-9_-]{0,39}", name
    ):
        raise ValueError("invalid branch")
    return root / (name + ".head")


def _read(path, limit):
    with store._reader(path) as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("oversize segment")
    return raw


def _current(root, name):
    raw = _read(_head(root, name), 67)
    pin = schema.decode(raw)
    schema.digest(pin)
    if store._line(pin) != raw:
        raise ValueError("invalid head")
    return pin


@contextmanager
def _lock(root):
    fd = os.open(_path(root), os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def _blob(root, raw, suffix):
    digest = store._digest(raw)
    path = root / (digest + suffix)
    try:
        store._publish(path, [raw])
    except FileExistsError:
        if _read(path, len(raw)) != raw:
            raise ValueError("damaged shared segment") from None
    return digest


def _advance(path, revision, fd):
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".agentsave-")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(store._line(revision))
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        os.fsync(fd)
    finally:
        Path(name).unlink(missing_ok=True)


def _chain(root, revision, *, reader=None):
    read = _read if reader is None else reader
    chain = []
    total = count = 0
    while True:
        schema.digest(revision)
        if len(chain) >= MAX_NODES:
            raise ValueError("snapshot limit reached")
        raw = read(root / (revision + ".node"), schema.MAX_BODY - total)
        if store._digest(raw) != revision:
            raise ValueError("damaged node")
        total += len(raw)
        node = schema.decode(raw)
        schema.fields(node, {"format", "previous", "checkpoint", "context", "rows"})
        if node["format"] != "AgentSegment/1":
            raise ValueError("unknown segment")
        schema.digest(node["checkpoint"])
        schema.sequence(node["rows"])
        count += len(node["rows"])
        if count > schema.MAX_EVENTS:
            raise ValueError("too many events")
        for digest in node["rows"]:
            schema.digest(digest)
        ctx = node["context"]
        if node["previous"] is None:
            schema.fields(ctx, schema.STATE_KEYS)
            schema.context(ctx)
        else:
            if not isinstance(ctx, dict) or ctx.keys() - {"working", "tasks"}:
                raise ValueError("invalid delta")
            schema.context({"identity": "i", "working": "", "tasks": [], **ctx})
        if store._line(node) != raw:
            raise ValueError("noncanonical segment")
        chain.append((revision, node))
        revision = node["previous"]
        if revision is None:
            return chain[::-1], total


def _materialize(root, chain, donor=None, *, reader=None):
    read = _read if reader is None else reader
    state = {"events": []}
    used = []
    size = 0
    for _, node in chain:
        state.update(node["context"])
        for digest in node["rows"]:
            n = len(state["events"])
            try:
                raw = read(root / (digest + ".row"), schema.MAX_ROW)
                if store._digest(raw) != digest:
                    raise ValueError("damaged evidence")
            except (FileNotFoundError, ValueError):
                if donor is None or n >= len(donor):
                    raise ValueError("missing or damaged evidence") from None
                raw = store._line(donor[n])
                used.append(n + 1)
                if store._digest(raw) != digest:
                    raise ValueError("obsolete or incompatible evidence") from None
            size += len(raw)
            if size > schema.MAX_BODY:
                raise ValueError("oversize history")
            item = schema.decode(raw)
            schema.event(item)
            if store._line(item) != raw:
                raise ValueError("noncanonical evidence")
            state["events"].append(item)
    parent = chain[-2][1]["checkpoint"] if len(chain) > 1 else None
    checkpoint, chunks = store._encode(state, parent)
    if checkpoint != chain[-1][1]["checkpoint"]:
        raise ValueError("wrong reconstructed checkpoint")
    return state, parent, chunks, used


def _append(root, chain, size, state, delta):
    if len(chain) >= MAX_NODES:
        raise ValueError("snapshot limit reached")
    parent = chain[-1][1]["checkpoint"] if chain else None
    pin, chunks = store._encode(state, parent)
    added = delta.get("events", [])
    rows = chunks[len(chunks) - len(added) :]
    previous = chain[-1][0] if chain else None
    raw = _node(previous, pin, delta, rows, size)
    return _stage(root, raw, rows), pin, parent


def _node(previous, pin, delta, rows, size):
    if any(e["source"].startswith("inherited:") for e in delta.get("events", [])):
        raise ValueError("reserved source")
    ctx = {k: v for k, v in delta.items() if k != "events"}
    raw = store._line(
        {
            "format": "AgentSegment/1",
            "previous": previous,
            "checkpoint": pin,
            "context": ctx,
            "rows": [store._digest(r) for r in rows],
        }
    )
    if size + len(raw) > schema.MAX_BODY:
        raise ValueError("oversize chain")
    return raw


def _stage(root, raw, rows):
    for row in rows:
        _blob(root, row, ".row")
    return _blob(root, raw, ".node")


def _prepare(chain, size, chunks, updates):
    # These chunks come from the verified loose base, never a caller or sidecar.
    header = schema.decode(chunks[1])
    index = header.pop("index")
    summary = header.pop("summary")
    total = sum(entry[2] for entry in index)
    previous, tip = chain[-1]
    parent = tip["checkpoint"]
    batch = []
    for delta in updates:
        events = store._additions(delta)
        header.update({k: v for k, v in delta.items() if k != "events"})
        schema.context(header)
        rows, total = store._extend_index(index, summary, total, events)
        pin, _ = store._manifest(header, parent, index, summary)
        raw = _node(previous, pin, delta, rows, size)
        batch.append((raw, rows))
        previous, parent = store._digest(raw), pin
        size += len(raw)
    return batch, previous


@dataclass(frozen=True)
class Segments:
    root: Path
    name: str
    revision: str
    checkpoint: str
    _parent: str | None
    _state: dict = field(repr=False, compare=False)

    @classmethod
    def create(cls, path, state):
        root = _path(path)
        state = copy.deepcopy(state)
        root.mkdir(mode=0o700)
        with _lock(root):
            rev, pin, parent = _append(root, [], 0, state, state)
            store._publish(_head(root, "main"), [store._line(rev)])
        fd = os.open(root.parent, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return cls(root, "main", rev, pin, parent, state)

    @classmethod
    def open(cls, path, name, *, expected=None):
        root = _path(path)
        rev = _current(root, name)
        if expected is not None and rev != expected:
            raise ValueError("unexpected branch revision")
        chain, _ = _chain(root, rev)
        state, parent, _, _ = _materialize(root, chain)
        return cls(root, name, rev, chain[-1][1]["checkpoint"], parent, state)

    def restore(self):
        from ._graph import Node

        return copy.deepcopy(
            Node(
                "", None, self.name, self.checkpoint, self._parent, self._state
            ).restore(True)
        )

    def export(self, path):
        pin, chunks = store._encode(self._state, self._parent)
        if pin != self.checkpoint:
            raise ValueError("invalid snapshot")
        store._publish(Path(path), chunks)
        return pin

    def branch(self, name):
        with _lock(self.root):
            chain, _ = _chain(self.root, self.revision)
            state, parent, _, _ = _materialize(self.root, chain)
            store._publish(_head(self.root, name), [store._line(self.revision)])
            return Segments(
                self.root,
                name,
                self.revision,
                chain[-1][1]["checkpoint"],
                parent,
                state,
            )

    def record_many(self, updates, *, expected):
        """Retain every revision, but publish only the final head of a nonempty group."""
        schema.digest(expected)
        schema.sequence(updates)
        with _lock(self.root) as fd:
            if expected != self.revision or _current(self.root, self.name) != expected:
                raise ValueError("stale branch revision")
            chain, size = _chain(self.root, expected)
            if not 1 <= len(updates) <= MAX_NODES - len(chain):
                raise ValueError("invalid batch size")
            _, _, chunks, _ = _materialize(self.root, chain)
            batch, rev = _prepare(chain, size, chunks, updates)
            for raw, rows in batch:
                _stage(self.root, raw, rows)
            # Reopen from disk without the incremental index before publication.
            final, _ = _chain(self.root, rev)
            state, parent, _, _ = _materialize(self.root, final)
            pin = final[-1][1]["checkpoint"]
            _advance(_head(self.root, self.name), rev, fd)
            return Segments(self.root, self.name, rev, pin, parent, state)

    def record(self, update):
        with _lock(self.root) as fd:
            if _current(self.root, self.name) != self.revision:
                raise ValueError("stale branch revision")
            chain, total = _chain(self.root, self.revision)
            base, _, _, _ = _materialize(self.root, chain)
            delta = copy.deepcopy(update)
            state = store._apply(base, delta)
            rev, pin, parent = _append(self.root, chain, total, state, delta)
            _advance(_head(self.root, self.name), rev, fd)
            return Segments(self.root, self.name, rev, pin, parent, state)

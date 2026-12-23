"""One local timeline. Handles read a fixed revision; writes return a new handle."""

import copy
import os
import tempfile
from pathlib import Path

from . import host, schema, store
from ._graph import Graph

MAGIC = b"AgentTimeline/1 "
BACKUP = b"AgentBackup/1\n"


def _read(path, backup=False):
    with store._reader(path) as stream:
        if backup and stream.read(len(BACKUP)) != BACKUP:
            raise ValueError("expected timeline backup")
        tag = stream.readline(len(MAGIC) + 65)
        body = stream.read(schema.MAX_BODY + 1)
    if len(body) > schema.MAX_BODY or tag != _tag(body):
        raise ValueError("invalid or damaged timeline")
    return body


def _tag(body):
    return MAGIC + store._digest(MAGIC + body).encode() + b"\n"


def _replace(path, revision, data):
    # Lock the stable directory, not the inode that will be replaced.
    import fcntl

    directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        if store._digest(MAGIC + _read(path)) != revision:
            raise ValueError("stale timeline revision")
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".agentsave-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise
        os.fsync(directory)
    finally:
        os.close(directory)


def _encode(steps):
    try:
        body = store._line(steps)
    except (TypeError, RecursionError, UnicodeError):
        raise ValueError("invalid timeline data") from None
    if len(body) > schema.MAX_BODY:
        raise ValueError("timeline too large")
    return body


class Timeline:
    def __init__(self, path, body, expected=None):
        self._path = Path(path).absolute()
        self._revision = store._digest(MAGIC + body)
        if expected is not None and self.revision != expected:
            raise ValueError("wrong timeline revision")
        steps = schema.decode(body)
        self._graph = Graph(steps)
        if _encode(steps) != body:
            raise ValueError("noncanonical timeline")
        self._steps = steps
        self._data = _tag(body) + body

    @property
    def revision(self):
        return self._revision

    @property
    def path(self):
        return self._path

    @classmethod
    def open(cls, path, *, expected=None):
        return cls(path, _read(path), expected)

    @classmethod
    def create(cls, path, state):
        return cls._start(path, state, None)

    @classmethod
    def import_save(cls, path, source, *, expected):
        schema.digest(expected)
        base = store.restore(source, full=True, expected=expected)
        state = {k: base[k] for k in schema.STATE_KEYS | {"events"}}
        return cls._start(path, state, base["parent"])

    @classmethod
    def _start(cls, path, state, parent):
        result = cls(path, _encode([{"state": state, "parent": parent}]))
        store._publish(result.path, [result._data])
        return result

    def backup(self, path):
        """Write and independently re-read this revision in a new backup file."""
        store._publish(Path(path), [BACKUP, self._data])
        if _read(path, True) != self._data.split(b"\n", 1)[1]:
            raise ValueError("backup mismatch")
        return self.revision

    @classmethod
    def recover(cls, backup, destination, *, expected):
        schema.digest(expected)
        result = cls(destination, _read(backup, True), expected)
        store._publish(result.path, [result._data])
        return cls.open(destination, expected=expected)

    def _commit(self, op, **fields):
        return self._append([dict(op=op, **fields)])

    def _append(self, additions):
        # Round-trip only the new steps, isolating nested caller-owned values.
        delta = _encode(additions)
        fresh = schema.decode(delta)
        if _encode(fresh) != delta:
            raise ValueError("noncanonical timeline")
        # Splice two non-empty, canonical, LF-terminated arrays.
        body = self._data.split(b"\n", 1)[1][:-2] + b"," + delta[1:]
        if len(body) > schema.MAX_BODY:
            raise ValueError("timeline too large")
        result = copy.copy(self)
        result._steps = [*self._steps, *fresh]
        result._graph = self._graph.extended(fresh, len(result._steps))
        result._revision = store._digest(MAGIC + body)
        result._data = _tag(body) + body
        _replace(self.path, self.revision, result._data)
        return result

    def record(self, update):
        return self._commit("record", update=update)

    def record_many(self, updates):
        """Publish a nonempty list of updates together, retaining each checkpoint."""
        from ._graph import MAX_NODES

        schema.sequence(updates)
        if not 1 <= len(updates) <= MAX_NODES - len(self._graph.nodes):
            raise ValueError("invalid batch size")
        return self._append([{"op": "record", "update": u} for u in updates])

    def snapshot(self, name):
        return self._commit("snapshot", name=name)

    def branch(self, name, ref=None):
        return self._commit("branch", name=name, ref=ref)

    def rollback(self, ref):
        return self._commit("rollback", ref=ref)

    def switch(self, name):
        return self._commit("switch", name=name)

    def status(self) -> dict:
        g = self._graph
        return {
            "revision": self.revision,
            "node": g.key,
            "id": g.resolve().pin,
            "branch": g.active,
            "branches": g.branches.copy(),
            "snapshots": g.labels.copy(),
            "nodes": len(g.nodes),
            "steps": len(self._steps),
        }

    def restore(self, ref=None, *, expected=None, full=False) -> dict:
        node = self._graph.resolve(ref)
        if expected is not None and expected != node.pin:
            raise ValueError("not the expected checkpoint")
        return copy.deepcopy(node.restore(full))

    def export(self, path, ref=None):
        node = self._graph.resolve(ref)
        store._publish(Path(path), node.chunks())
        return node.pin

    def diff(self, left, right) -> dict:
        from itertools import zip_longest

        g = self._graph
        a = g.resolve(left)
        b = g.resolve(right)
        lctx = a.restore()
        rctx = b.restore()
        context = {
            key: {"left": lctx[key], "right": rctx[key]}
            for key in schema.STATE_KEYS | {"summary"}
            if lctx[key] != rctx[key]
        }
        pairs = zip_longest(a.state["events"], b.state["events"])
        events = [
            {"row": n, "left": x, "right": y}
            for n, (x, y) in enumerate(pairs, 1)
            if x != y
        ]
        return copy.deepcopy(
            {
                "left": a.key,
                "right": b.key,
                "common": g.common(a, b).key,
                "context": context,
                "events": events,
            }
        )

    def handoff(self, topic, *, expected, **options):
        """Materialize only the selected checkpoint in private temporary storage."""
        node = self._graph.resolve()
        if expected != node.pin:
            raise ValueError("not the expected checkpoint")
        # A bare value would hide that this observation came from another path.
        if (
            not options.get("evidence")
            and options.get("source") is None
            and options.get("as_of") is None
        ):
            for event in reversed(node.state["events"]):
                if event["topic"] == topic:
                    if event["source"].startswith("inherited:"):
                        raise ValueError(
                            "inherited value; request evidence for provenance"
                        )
                    break
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "selected.asav"
            self.export(path)
            return host.handoff(path, topic, expected=expected, **options)

    def accept(self, draft, *, approved):
        event = host._reviewed(
            draft, expected=self._graph.resolve().pin, approved=approved
        )
        return self.record({"events": [event]})

    def preview(self, name, donor, rows, at):
        g = self._graph
        state, originals, incoming = g.selection(name, donor, rows, at)
        target = g.resolve()
        source = g.resolve(donor)
        child, _ = store._encode(state, target.pin)
        current = target.restore()["summary"]
        replaces = {
            e["topic"]: current[e["topic"]] for e in incoming if e["topic"] in current
        }
        return store._line(
            {
                "format": "AgentInheritance/1",
                "revision": self.revision,
                "branch": name,
                "target": target.key,
                "parent": target.pin,
                "donor": source.key,
                "source": source.pin,
                "rows": rows,
                "originals": originals,
                "events": incoming,
                "replaces": replaces,
                "child": child,
            }
        )

    def merge(self, name, donor, rows, at, *, approved):
        schema.digest(approved)
        draft = self.preview(name, donor, rows, at)
        if store._digest(draft) != approved:
            raise ValueError("inheritance differs from approval")
        return self._commit(
            "merge", name=name, donor=self._graph.resolve(donor).key, rows=rows, at=at
        )

    def log(self):
        g = self._graph
        return [
            {
                "node": n.key,
                "previous": n.previous,
                "id": n.pin,
                "created_on": n.branch,
                "labels": [name for name, key in g.labels.items() if key == n.key],
                "tips": [name for name, key in g.branches.items() if key == n.key],
                "selected": n.key == g.key,
                "events": len(n.state["events"]),
            }
            for n in g.nodes.values()
        ]

    def explore(self, path, *, compare=None):
        from .explorer import render

        comparison = None if compare is None else self.diff(*compare)
        page = render(self.status(), self.log(), self._graph, comparison)
        store._publish(Path(path), [page])
        return {"revision": self.revision, "bytes": len(page)}

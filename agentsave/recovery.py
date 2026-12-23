"""Host-approved, separately pinned sources. Publish new .asav copies only."""

import os
import re

from . import schema, store
from .segments import _chain, _current, _lock, _materialize, _path, _read


def _corrections(events):
    links = []
    for n, row in enumerate(events, 1):
        source = row["source"]
        if not source.startswith("correction:"):
            continue
        m = re.fullmatch("correction:([1-9][0-9]{0,3})", source)
        if not m or not (k := int(m[1])) < n or events[k - 1]["topic"] != row["topic"]:
            raise ValueError("invalid correction link")
        links.append([k, n])
    return links


def _source(path, pin):
    with store._reader(path) as stream:

        def identity():
            st = os.fstat(stream.fileno())
            if not os.path.samestat(path.lstat(), st) or st.st_nlink != 1:
                raise ValueError("unbound source")
            return [st.st_dev, st.st_ino, st.st_ctime_ns, st.st_size]

        obj = identity()
        saved = store._restore_stream(stream, pin, True)
        if identity() != obj:
            raise ValueError("source changed")
        return obj, saved


def authorize(root, branch, destination, *, expected, sources):
    """At acceptance time, bind reviewed backup objects to a known-good head."""
    schema.digest(expected)
    root = _path(root)
    destination = _path(destination)
    if destination.is_relative_to(root) or not 1 <= len(sources) <= 16:
        raise ValueError("use an independent authority and 1 to 16 sources")
    with _lock(root):
        if _current(root, branch) != expected:
            raise ValueError("wrong head")
        chain, _ = _chain(root, expected)
        state, _, _, _ = _materialize(root, chain)
        lineage = {rev: node["checkpoint"] for rev, node in chain}
        approved = {}
        for path, rev in sources.items():
            path = _path(path)
            schema.digest(rev)
            if path.is_relative_to(root) or rev not in lineage or str(path) in approved:
                raise ValueError("need distinct independent ancestor or current copies")
            obj, _ = _source(path, lineage[rev])
            approved[str(path)] = {
                "object": obj,
                "revision": rev,
                "checkpoint": lineage[rev],
            }
        record = store._line(
            {
                "format": "AgentAuthority/1",
                "root": str(root),
                "branch": branch,
                "revision": expected,
                "checkpoint": lineage[expected],
                "sources": approved,
                "corrections": _corrections(state["events"]),
            }
        )
        if len(record) > schema.MAX_HEADER:
            raise ValueError("authority too large")
        store._publish(destination, [record])
        return store._digest(record)


def _approved(authority, source, expected):
    schema.digest(expected)
    raw = _read(_path(authority), schema.MAX_HEADER)
    if store._digest(raw) != expected:
        raise ValueError("wrong authority")
    a = schema.decode(raw)
    schema.fields(
        a,
        {
            "format",
            "root",
            "branch",
            "revision",
            "checkpoint",
            "sources",
            "corrections",
        },
    )
    if a["format"] != "AgentAuthority/1":
        raise ValueError("invalid authority")
    path = _path(source)
    entry = a["sources"].get(str(path))
    if entry is None:
        raise ValueError("unapproved source")
    obj, saved = _source(path, entry["checkpoint"])
    if obj != entry["object"]:
        raise ValueError("replaced source")
    return a, entry, saved


def _publish(a, entry, destination, state, parent, rows):
    dest = _path(destination)
    if dest.is_relative_to(a["root"]):
        raise ValueError("publish outside the store")
    checkpoint, chunks = store._encode(state, parent)
    if (
        checkpoint != a["checkpoint"]
        or _corrections(state["events"]) != a["corrections"]
    ):
        raise ValueError("not the accepted history")
    store._publish(dest, chunks)
    store.verify(dest, expected=checkpoint)
    return {
        "branch": a["branch"],
        "revision": a["revision"],
        "checkpoint": checkpoint,
        "donor": entry["revision"],
        "rows": rows,
        "corrections": a["corrections"],
    }


def recover(authority, source, destination, *, expected):
    """Independent full restore at the externally selected acceptance point."""
    a, entry, saved = _approved(authority, source, expected)
    if entry["revision"] != a["revision"]:
        raise ValueError("historical source cannot replace current state")
    state = {k: saved[k] for k in schema.STATE_KEYS | {"events"}}
    return _publish(
        a,
        entry,
        destination,
        state,
        saved["parent"],
        list(range(1, len(saved["events"]) + 1)),
    )


def repair(authority, source, destination, *, expected):
    """Substitute only absent or damaged observations, never metadata or context."""
    a, entry, saved = _approved(authority, source, expected)
    root = _path(a["root"])
    with _lock(root):
        if _current(root, a["branch"]) != a["revision"]:
            raise ValueError("stale branch")
        chain, _ = _chain(root, a["revision"])
        state, parent, _, used = _materialize(root, chain, saved["events"])
        if not used:
            raise ValueError("no missing evidence")
        return _publish(a, entry, destination, state, parent, used)

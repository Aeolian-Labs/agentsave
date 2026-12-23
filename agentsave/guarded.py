"""Opt-in, single-observation recovery with a host-controlled witness directory."""

import os
import secrets
from pathlib import Path

from . import recovery, schema, store
from .segments import _advance, _chain, _current, _lock, _materialize, _path, _read


def _separate(witness, root, *files):
    if witness.is_relative_to(root) or root.is_relative_to(witness):
        raise ValueError("need a separate witness")
    for path in files:
        if path.is_relative_to(root) or path.is_relative_to(witness):
            raise ValueError("use independent files")


def _versions(events):
    # Each correction belongs to one original observation, including corrections
    # of corrections. The last edit to that family is its current version.
    links = recovery._corrections(events)
    origin = list(range(len(events) + 1))
    latest = origin.copy()
    for before, after in links:
        origin[after] = origin[before]
        latest[origin[after]] = after
    return links, [latest[k] for k in origin]


def _check(witness, expected):
    schema.digest(expected)
    if _current(witness, "latest") != expected:
        raise ValueError("stale witness or pin")


def _commit(witness, fd, dest, a):
    raw = store._line(a)
    if len(raw) > schema.MAX_HEADER:
        raise ValueError("oversize permit")
    store._publish(dest, [raw])
    pin = store._digest(raw)
    _advance(witness / "latest.head", pin, fd)
    _check(witness, pin)
    return pin


def issue(
    root, branch, destination, witness, *, expected, source, ancestor, grants, previous
):
    """Explicit full replacement. Map donor row to latest linked version number."""
    root, source, destination, witness = map(
        _path, (root, source, destination, witness)
    )
    _separate(witness, root, source, destination)
    schema.digest(expected)
    schema.digest(ancestor)
    if type(grants) is not dict or not 1 <= len(grants) <= schema.MAX_EVENTS:
        raise ValueError("invalid grant list")
    if previous is None:
        witness.mkdir(mode=0o700)
        fd = os.open(witness.parent, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    with _lock(witness) as fd, _lock(root):
        scope = store._line([str(root), branch])
        if previous is not None:
            _check(witness, previous)
            if _read(witness / "scope", schema.MAX_ROW) != scope:
                raise ValueError("wrong scope")
        else:
            store._publish(witness / "scope", [scope])
        if _current(root, branch) != expected:
            raise ValueError("wrong branch head")
        chain, _ = _chain(root, expected)
        lineage = {rev: n["checkpoint"] for rev, n in chain}
        if ancestor not in lineage:
            raise ValueError("not an ancestor")
        state, _, _, _ = _materialize(root, chain)
        obj, backup = recovery._source(source, lineage[ancestor])
        events = state["events"]
        links, versions = _versions(events)
        approved = {}
        for row, version in grants.items():
            if (
                type(row) is not int
                or not 1 <= row <= len(backup["events"])
                or row > len(events)
            ):
                raise ValueError("row unavailable")
            if type(version) is not int or version != versions[row]:
                raise ValueError("superseded version")
            if backup["events"][row - 1] != events[row - 1]:
                raise ValueError("wrong observation")
            approved[str(row)] = version
        a = {
            "format": "AgentPermit/1",
            "root": str(root),
            "branch": branch,
            "witness": str(witness),
            "revision": expected,
            "checkpoint": lineage[expected],
            "source": str(source),
            "object": obj,
            "donor": ancestor,
            "backup": lineage[ancestor],
            "corrections": links,
            "grants": approved,
            "previous": previous,
            "epoch": secrets.token_hex(16),
        }
        return _commit(witness, fd, destination, a)


def _policy(policy, witness, expected):
    schema.digest(expected)
    raw = _read(_path(policy), schema.MAX_HEADER)
    if store._digest(raw) != expected:
        raise ValueError("wrong permit")
    a = schema.decode(raw)
    if a.get("format") != "AgentPermit/1" or a.get("witness") != str(witness):
        raise ValueError("wrong witness")
    return a


def _permit(policy, witness, expected, row):
    a = _policy(policy, witness, expected)
    if (
        type(row) is not int
        or not 1 <= row <= schema.MAX_EVENTS
        or str(row) not in a["grants"]
    ):
        raise ValueError("row not granted")
    return a


def _load(policy, witness, expected, row):
    _check(witness, expected)
    return _permit(policy, witness, expected, row)


def _withdrawal(policy, witness, destination, expected, row):
    # Deterministic: the prior independently pinned bytes and the exact row
    # suffice to reconstruct the successor, never to decide if it took effect.
    a = _permit(policy, witness, expected, row)
    _separate(witness, Path(a["root"]), destination)
    del a["grants"][str(row)]
    a["previous"] = expected
    raw = store._line(a)
    if len(raw) > schema.MAX_HEADER:
        raise ValueError("oversize permit")
    return raw, store._digest(raw)


def _vacant(destination):
    # Reject known conflicts early. The actual publish still uses no-replace.
    try:
        destination.lstat()
    except FileNotFoundError:
        if not destination.parent.is_dir():
            raise ValueError("missing permit directory") from None
    else:
        raise FileExistsError(destination)


def withdraw(policy, witness, destination, *, expected, row):
    """Withdraw one row. Commit at witness replacement, before publishing the permit."""
    witness, destination = map(_path, (witness, destination))
    with _lock(witness) as fd:
        _check(witness, expected)
        raw, pin = _withdrawal(policy, witness, destination, expected, row)
        _vacant(destination)
        _advance(witness / "latest.head", pin, fd)
        _check(witness, pin)
        store._publish(destination, [raw])
        return pin


def finish_withdrawal(policy, witness, destination, *, expected, row):
    """Finish only an already witnessed removal. Never advance or reset the witness."""
    witness, destination = map(_path, (witness, destination))
    with _lock(witness) as fd:
        raw, pin = _withdrawal(policy, witness, destination, expected, row)
        _check(witness, pin)
        os.fsync(fd)
        try:
            store._publish(destination, [raw])
        except FileExistsError:
            if _read(destination, len(raw)) != raw:
                raise ValueError("conflicting permit") from None
            parent = os.open(destination.parent, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        return pin


def _proof(witness, path, a, row):
    obj, saved = recovery._source(path, a["checkpoint"])
    # Bind actual row use to this output object. Do not trust a caller's label.
    key = store._digest(store._line([str(path), obj]))
    proof = store._line([a["epoch"], row, a["grants"][str(row)], a["checkpoint"]])
    return witness / (key + ".use"), proof, saved


def repair(policy, witness, destination, *, expected, row):
    """Publish only the exact accepted checkpoint with the single named hole."""
    witness, dest = map(_path, (witness, destination))
    with _lock(witness):
        a = _load(policy, witness, expected, row)
        root = _path(a["root"])
        _separate(witness, root, dest)
        with _lock(root):
            if _current(root, a["branch"]) != a["revision"]:
                raise ValueError("stale branch")
            obj, backup = recovery._source(_path(a["source"]), a["backup"])
            if obj != a["object"]:
                raise ValueError("source replaced")
            chain, _ = _chain(root, a["revision"])
            donor = [None] * (row - 1) + [backup["events"][row - 1]]
            state, parent, _, used = _materialize(root, chain, donor)
            if (
                used != [row]
                or _versions(state["events"])[1][row] != a["grants"][str(row)]
            ):
                raise ValueError("wrong gap or version")
            result = recovery._publish(
                a, {"revision": a["donor"]}, dest, state, parent, used
            )
            entry, proof, _ = _proof(witness, dest, a, row)
            store._publish(entry, [proof])
            result["version"] = a["grants"][str(row)]
            return result


def reopen(policy, witness, path, *, expected, row):
    """Check the original publication against current permission before use."""
    witness, path = map(_path, (witness, path))
    with _lock(witness):
        a = _load(policy, witness, expected, row)
        root = _path(a["root"])
        _separate(witness, root, path)
        with _lock(root):
            if _current(root, a["branch"]) != a["revision"]:
                raise ValueError("stale branch")
            entry, proof, saved = _proof(witness, path, a, row)
            if _read(entry, len(proof)) != proof:
                raise ValueError("unverified repair")
            return saved

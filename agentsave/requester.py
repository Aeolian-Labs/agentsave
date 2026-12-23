"""Optional requester-side hold across withdrawal and lost acknowledgments."""

import os
from pathlib import Path

from . import guarded, store
from .segments import _advance, _blob, _current, _lock, _path, _read


def _paths(book, policy, witness, expected, *outputs):
    book, policy, witness = map(_path, (book, policy, witness))
    a = guarded._policy(policy, witness, expected)
    guarded._separate(book, witness)
    guarded._separate(book, Path(a["root"]), policy, Path(a["source"]), *outputs)
    return book, policy, witness


def _record(book, witness, phase, *fields):
    return store._line(["AgentRequest/1", str(book), str(witness), phase, *fields])


def _matches(book, raw):
    key = _current(book, "latest")
    return (
        key == store._digest(raw) and _read(book / (key + ".request"), len(raw)) == raw
    )


def _save(book, fd, raw):
    key = _blob(book, raw, ".request")
    _advance(book / "latest.head", key, fd)
    if not _matches(book, raw):
        raise ValueError("requester write mismatch")


def _ready(book, witness, pin):
    if not _matches(book, _record(book, witness, "ready", pin)):
        raise ValueError("requester pending or stale")


def enroll(book, policy, witness, *, expected):
    """Bind a new, separately retained requester directory to one current permit."""
    book, policy, witness = _paths(book, policy, witness, expected)
    book.mkdir(mode=0o700)
    parent = os.open(book.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)
    with _lock(book) as fd, _lock(witness):
        guarded._check(witness, expected)
        _save(book, fd, _record(book, witness, "ready", expected))


def repair(book, policy, witness, destination, *, expected, row):
    """Require requester confirmation throughout guarded publication."""
    dest = _path(destination)
    book, policy, witness = _paths(book, policy, witness, expected, dest)
    with _lock(book):
        _ready(book, witness, expected)
        return guarded.repair(policy, witness, dest, expected=expected, row=row)


def reopen(book, policy, witness, path, *, expected, row):
    """Require requester confirmation as well as the original proof of use."""
    path = _path(path)
    book, policy, witness = _paths(book, policy, witness, expected, path)
    with _lock(book):
        _ready(book, witness, expected)
        return guarded.reopen(policy, witness, path, expected=expected, row=row)


def _confirm(book, fd, witness, dest, raw, pin):
    with _lock(witness):
        guarded._check(witness, pin)
        if _read(dest, len(raw)) != raw:
            raise ValueError("withdrawal receipt mismatch")
        ready = _record(book, witness, "ready", pin)
        if _matches(book, ready):
            os.fsync(fd)
        else:
            _save(book, fd, ready)
        return pin


def withdraw(book, policy, witness, destination, *, expected, row):
    """Save exact intent before dispatch. Never resend a pending request."""
    dest = _path(destination)
    book, policy, witness = _paths(book, policy, witness, expected, dest)
    with _lock(book) as fd:
        _ready(book, witness, expected)
        with _lock(witness):
            guarded._check(witness, expected)
            raw, pin = guarded._withdrawal(policy, witness, dest, expected, row)
            guarded._vacant(dest)
            _save(book, fd, _record(book, witness, "pending", expected, row, pin))
        result = guarded.withdraw(policy, witness, dest, expected=expected, row=row)
        if result != pin:
            raise ValueError("unexpected withdrawal reply")
        return _confirm(book, fd, witness, dest, raw, pin)


def reconcile(book, policy, witness, destination, *, expected, row):
    """Recover the reply for this request only. Never initiate a withdrawal."""
    dest = _path(destination)
    book, policy, witness = _paths(book, policy, witness, expected, dest)
    with _lock(book) as fd:
        raw, pin = guarded._withdrawal(policy, witness, dest, expected, row)
        pending = _record(book, witness, "pending", expected, row, pin)
        if not _matches(book, pending):
            _ready(book, witness, pin)  # Already confirmed; still verify the service.
        result = guarded.finish_withdrawal(
            policy, witness, dest, expected=expected, row=row
        )
        if result != pin:
            raise ValueError("unexpected withdrawal reply")
        return _confirm(book, fd, witness, dest, raw, pin)

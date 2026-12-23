"""Linux synthetic requester restart checks. Run as python3 -BS -m experiments.requester_cuts."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, guarded, requester, store


def _event(i, value, source="log"):
    return {
        "at": f"2040-01-{i:02d}T00:00:00Z",
        "topic": "route",
        "value": value,
        "reason": "inspection",
        "source": source,
    }


def _setup(d):
    old = d / "backup.asav"
    first = Segments.create(
        d / "base.aseg",
        {
            "identity": "i",
            "working": "",
            "tasks": [],
            "events": [_event(1, "D"), _event(2, "F")],
        },
    )
    first.export(old)
    tip = first.record(
        {"events": [_event(3, "L", "correction:1"), _event(4, "D", "correction:3")]}
    )
    tip.export(d / "exact.asav")
    a, w, book = d / "a.authority", d / "w.awit", d / "host.areq"
    pin = guarded.issue(
        first.root,
        "main",
        a,
        w,
        expected=tip.revision,
        ancestor=first.revision,
        grants={1: 4, 2: 2},
        source=old,
        previous=None,
    )
    requester.enroll(book, a, w, expected=pin)
    gap = first.root / (store._digest(store._line(_event(1, "D"))) + ".row")
    gap.unlink()
    requester.repair(book, a, w, d / "copy.asav", expected=pin, row=1)
    return pin, gap


def _interrupt(d, pin, row, cut):
    book, w, dest = d / "host.areq", d / "w.awit", d / "b.authority"
    replace, advance, publish = os.replace, requester._advance, store._publish
    calls = 0

    def stop(n):
        if cut == n:
            os._exit(n)

    def replacing(src, path):
        if path == book / "latest.head":
            stop(71 if calls == 1 else 75)
        replace(src, path)

    def advancing(path, key, fd):
        nonlocal calls
        calls += 1
        advance(path, key, fd)
        stop(72 if calls == 1 else 76)

    def service(path, key, fd):
        assert path == w / "latest.head"
        advance(path, key, fd)
        stop(73)

    def publishing(path, chunks):
        publish(path, chunks)
        if path == dest:
            stop(74)

    with (
        patch.object(os, "replace", replacing),
        patch.object(requester, "_advance", advancing),
        patch.object(guarded, "_advance", service),
        patch.object(store, "_publish", publishing),
    ):
        requester.withdraw(book, d / "a.authority", w, dest, expected=pin, row=row)
    raise AssertionError("cut not reached")


def _pair(api, args, d, pin, name):
    result = []
    exact = (d / "exact.asav").read_bytes()
    for action, path in [
        (api.reopen, d / "copy.asav"),
        (api.repair, d / (name + ".asav")),
    ]:
        try:
            saved = action(*args, path, expected=pin, row=1)
        except ValueError as exc:
            if action == api.repair:
                assert not path.exists()
            result.append(str(exc))
        else:
            assert path.read_bytes() == exact
            if action == api.reopen:
                assert [e["value"] for e in saved["events"]] == ["D", "F", "L", "D"]
            result.append("exact")
    assert result[0] == result[1], result
    return result[0]


def _stat(path):
    if not path.exists():
        return None
    st = path.stat()
    return st.st_ino, st.st_ctime_ns, path.read_bytes()


def _inspect(d, pin, row, cut):
    book, w, a, b = d / "host.areq", d / "w.awit", d / "a.authority", d / "b.authority"
    args = (book, a, w)
    head = w / "latest.head"
    local = book / "latest.head"
    old = _pair(guarded, (a, w), d, pin, "old")
    current = _pair(requester, args, d, pin, "current")
    assert (d / "copy.asav").read_bytes() == (d / "exact.asav").read_bytes()
    before = [_stat(p) for p in (head, local, b)]
    post = None
    with patch.object(guarded, "withdraw", side_effect=AssertionError("resent")):
        try:
            new = requester.reconcile(*args, b, expected=pin, row=row)
        except ValueError as exc:
            reply = str(exc)
            assert before == [_stat(p) for p in (head, local, b)]
        else:
            reply = "confirmed"
            assert before[0] == _stat(head) and new == store._digest(b.read_bytes())
            assert json.loads(head.read_bytes()) == new
            after = [_stat(p) for p in (head, local, b)]
            assert requester.reconcile(*args, b, expected=pin, row=row) == new
            assert after == [_stat(p) for p in (head, local, b)]
            post = _pair(requester, (book, b, w), d, new, "after")
    print(
        json.dumps(
            {"guarded": old, "requester": current, "reconcile": reply, "post": post}
        )
    )


def _child(fn, d, pin, row, cut):
    # Pass only synthetic inputs to an unprimed interpreter.
    code = (
        "from pathlib import Path; import sys; from experiments import requester_cuts as m; "
        "getattr(m,sys.argv[1])(Path(sys.argv[2]),sys.argv[3],int(sys.argv[4]),int(sys.argv[5]))"
    )
    p = subprocess.run(
        [sys.executable, "-BS", "-c", code, fn.__name__, d, pin, str(row), str(cut)],
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert not p.stderr and p.returncode == (cut if fn == _interrupt else 0), (
        fn.__name__,
        p.returncode,
        p.stderr,
    )
    return p


def _case(d, row, cut, rewind):
    pin, gap = _setup(d)
    w, book = d / "w.awit", d / "host.areq"
    head = w / "latest.head"
    old = head.read_bytes()
    assert json.loads(old) == pin
    permit = (d / "a.authority").read_bytes()
    successor = json.loads(permit)
    del successor["grants"][str(row)]
    successor["previous"] = pin
    raw = store._line(successor)
    new = store._digest(raw)
    stopped = _child(_interrupt, d, pin, row, cut)
    assert not stopped.stdout
    advanced = json.loads(head.read_bytes()) != pin
    issued = (d / "b.authority").exists()
    assert advanced == (cut >= 73) and issued == (cut >= 74)
    if issued:
        assert (d / "b.authority").read_bytes() == raw
    if advanced:
        assert head.read_bytes() == store._line(new)
    key = json.loads((book / "latest.head").read_bytes())
    record = (book / (key + ".request")).read_bytes()
    state = (
        ["ready", pin]
        if cut == 71
        else ["ready", new]
        if cut == 76
        else ["pending", pin, row, new]
    )
    assert store._digest(record) == key and record == store._line(
        ["AgentRequest/1", str(book), str(w), *state]
    )
    if rewind:
        head.write_bytes(old)
    result = json.loads(_child(_inspect, d, pin, row, cut).stdout)
    assert not gap.exists() and (d / "a.authority").read_bytes() == permit
    assert result["guarded"] == (
        "stale witness or pin" if advanced and not rewind else "exact"
    )
    assert result["requester"] == (
        "exact" if cut == 71 else "requester pending or stale"
    )
    if advanced and not rewind:
        assert (
            result["reconcile"] == "confirmed"
            and (d / "b.authority").read_bytes() == raw
        )
        assert result["post"] == ("exact" if row == 2 else "row not granted")
    else:
        assert result["post"] is None and result["reconcile"] == (
            "requester pending or stale" if cut == 71 else "stale witness or pin"
        )
    return {
        "exit": stopped.returncode,
        "row": row,
        "rewind": rewind,
        "advanced": advanced,
        "issued": issued,
        "local": state[0],
        **result,
    }


def run():
    if not __debug__:
        raise RuntimeError("checks require assertions")
    rows = []
    for row in (1, 2):
        for cut in range(71, 77):
            for rewind in (False, True):
                with tempfile.TemporaryDirectory() as tmp:
                    rows.append(_case(Path(tmp), row, cut, rewind))
    return rows


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))

"""Disposable permission, revision and rewind checks on real guarded copies."""

import json
import tempfile
from collections import Counter
from itertools import product
from pathlib import Path

from agentsave import Segments, guarded, store

from .twins import stamp


def exercise(first, other):
    stats = Counter()

    def deny(fn, *args, reason, **kwargs):
        try:
            fn(*args, **kwargs)
        except (ValueError, FileNotFoundError) as error:
            if reason not in str(error):
                raise
            stats["refused"] += 1
        else:
            raise AssertionError("unexpected acceptance")

    def row(t, v, source="field"):
        return {
            "topic": "trial",
            "at": stamp(t),
            "source": source,
            "value": v,
            "reason": "inspection",
        }

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        root = d / "root.aseg"
        w = d / "w.awit"
        src = d / "old.asav"
        a, b, c, f = [d / (name + ".authority") for name in "abcf"]
        tip = Segments.create(
            root,
            {
                "identity": "i",
                "working": "",
                "tasks": [],
                "events": [row(1, first), row(2, other)],
            },
        )
        ancestor = tip.revision
        tip.export(src)

        def issue(dest, version, prev):
            return guarded.issue(
                root,
                "main",
                dest,
                w,
                expected=tip.revision,
                source=src,
                ancestor=ancestor,
                grants={1: version, 2: 2},
                previous=prev,
            )

        old = issue(a, 1, None)
        change = "L" if first == "D" else "D"
        tip = tip.record({"events": [row(3, change, "correction:1")]})
        deny(issue, b, 1, old, reason="superseded")
        tip = tip.record({"events": [row(4, first, "correction:3")]})
        deny(issue, b, 1, old, reason="superseded")
        new = issue(b, 4, old)
        original = d / "intact.asav"
        tip.export(original)
        missing = root / (store._digest(store._line(row(1, first))) + ".row")
        missing.unlink()

        def fill(policy, pin, tag, limit=False):
            path = d / tag
            result = guarded.repair(policy, w, path, expected=pin, row=1)
            got = guarded.reopen(policy, w, path, expected=pin, row=1)
            if (
                got != tip.restore()
                or original.read_bytes() != path.read_bytes()
                or result["version"] != 4
                or missing.exists()
            ):
                raise AssertionError("wrong repair")
            stats["joint_rewind_only" if limit else "restored"] += 1

        fill(b, new, "one")
        fail = d / "denied"
        deny(guarded.repair, b, w, fail, expected=new, row=2, reason="incompatible")
        # A withdrawal elsewhere does not spoil this receipt or prevent another repair.
        partial = guarded.withdraw(b, w, c, expected=new, row=2)
        if guarded.reopen(c, w, d / "one", expected=partial, row=1) != tip.restore():
            raise AssertionError("unrelated loss")
        fill(c, partial, "two")
        fill(c, partial, "three")
        head = w / "latest.head"
        older = head.read_bytes()
        revoked = guarded.withdraw(c, w, f, expected=partial, row=1)
        deny(guarded.repair, f, w, fail, expected=revoked, row=1, reason="not granted")
        deny(
            guarded.reopen,
            f,
            w,
            d / "one",
            expected=revoked,
            row=1,
            reason="not granted",
        )
        deny(
            guarded.repair, c, w, fail, expected=partial, row=1, reason="stale witness"
        )
        head.unlink()
        deny(guarded.repair, c, w, fail, expected=partial, row=1, reason="No such file")
        head.write_bytes(older)
        deny(
            guarded.repair, f, w, fail, expected=revoked, row=1, reason="stale witness"
        )
        if fail.exists():
            raise AssertionError("published on refusal")
        fill(c, partial, "limit", True)
        return stats


if __name__ == "__main__":
    print(
        json.dumps(
            {a + b: exercise(a, b) for a, b in product("DL", repeat=2)}, sort_keys=True
        )
    )

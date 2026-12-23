"""Exhaust the ten-day D/L histories with the real segmented recovery API."""

import json
import tempfile
from itertools import product
from pathlib import Path

from agentsave import Segments, restore, store
from agentsave.recovery import authorize, repair

from .twins import stamp


def question(s):
    return next((s[i + 2] for i in range(8) if s[i : i + 2] == "LL"), "-")


def uncertain(s, index):
    def index_dd(h):
        return [(i, h[i + 2]) for i in range(8) if h[i : i + 2] == "DD"]

    alt = s[:index] + ("D" if s[index] == "L" else "L") + s[index + 1 :]
    return index_dd(s) == index_dd(alt) and question(s) != question(alt)


def drill(s):
    with tempfile.TemporaryDirectory() as folder:
        d = Path(folder)
        root = d / "faults.aseg"
        rows = [
            {
                "at": stamp(i),
                "topic": "fault",
                "source": "sensor",
                "reason": "report",
                "value": v,
            }
            for i, v in enumerate(s, 1)
        ]
        old = Segments.create(
            root, {"identity": "unit", "working": "", "tasks": [], "events": rows[:9]}
        )
        new = old.record({"events": rows[9:]})
        old.export(d / "old")
        new.export(d / "new")
        current = (d / "new").read_bytes()
        (d / "copy").write_bytes(current)
        pin = authorize(
            root,
            "main",
            d / "policy",
            expected=new.revision,
            sources={d / "old": old.revision, d / "new": new.revision},
        )
        for i, row in enumerate(rows):
            hole = root / (store._digest(store._line(row)) + ".row")
            hole.rename(d / "missing")
            checks = []
            for source, expected in [("old", i < 9), ("new", True), ("copy", False)]:
                out = d / "recovered"
                try:
                    receipt = repair(d / "policy", d / source, out, expected=pin)
                except ValueError:
                    if expected or out.exists():
                        raise
                    checks.append(False)
                else:
                    reopened = restore(out, full=True, expected=new.checkpoint)
                    if (
                        not expected
                        or receipt["rows"] != [i + 1]
                        or reopened["events"] != rows
                        or out.read_bytes() != current
                        or hole.exists()
                    ):
                        raise AssertionError("incorrect recovery")
                    out.unlink()
                    checks.append(True)
            (d / "missing").rename(hole)
            yield ["?" if uncertain(s, i) else question(s), question(s), *checks]


def matrix():
    rows = [r for bits in product("DL", repeat=10) for r in drill("".join(bits))]
    return {
        "columns": ["before", "answer", "ancestor", "current", "unapproved"],
        "rows": rows,
        "accepted": [sum(r[i] for r in rows) for i in (2, 3, 4)],
        "uncertain": sum(r[0] == "?" for r in rows),
        "rescued": sum(r[0] == "?" and r[2] for r in rows),
    }


if __name__ == "__main__":
    print(json.dumps(matrix(), separators=(",", ":")))

"""Controlled divergence on a single historical observation, no model or live input."""

import tempfile
from pathlib import Path

from .timeline import Timeline


def _events(day, letters):
    return [
        {
            "at": f"2040-03-{i:02}T12:00:00Z",
            "topic": "fault",
            "value": v,
            "source": "log",
            "reason": "Daily reading from unit 7.",
        }
        for i, v in enumerate(letters, day)
    ]


def _decision(state):
    sequence = "".join(e["value"] for e in state["events"])
    return sequence.partition("LL")[2][:1] or None


def demonstrate_timeline(keep=None):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        path = folder / "lab.atime"
        t = Timeline.create(
            path,
            {
                "identity": "Unit 7 analyst",
                "working": "Collect reports",
                "tasks": ["Inspect day 5"],
                "events": _events(1, "DDLL"),
            },
        ).snapshot("day4")
        early = t.restore(full=True)

        def advance(t, letter):
            return t.record(
                {
                    "working": "Review ten readings",
                    "tasks": ["Check day 11"],
                    "events": _events(5, letter + "LLLLL"),
                }
            )

        t = advance(t, "D").snapshot("first")
        original = t.restore(full=True)
        t = t.rollback("day4")
        if t.restore(full=True) != early:
            raise ValueError("rollback mismatch")
        t = advance(t.branch("alternative"), "L")
        other = t.restore(full=True)
        diff = t.diff("first", "alternative")
        rows = [e["row"] for e in diff["events"]]
        decisions = []
        packets = []
        for branch, expected in [
            ("main", original),
            ("alternative", other),
            ("main", original),
        ]:
            t = t.switch(branch)
            t = Timeline.open(path, expected=t.revision)
            full = t.restore(full=True, expected=expected["id"])
            if full != expected:
                raise ValueError("cross-branch state")
            decisions.append(_decision(full))
            packets.append(
                t.handoff("fault", expected=full["id"], with_context=True).payload
            )
        t = t.record(
            {"working": "Day 11 recorded", "tasks": [], "events": _events(11, "D")}
        )
        if (
            t.restore("first", full=True) != original
            or t.restore("alternative", full=True) != other
        ):
            raise ValueError("snapshot changed")
        backup = folder / "copy"
        t.backup(backup)
        recovered = Timeline.recover(
            backup, folder / "recovered.atime", expected=t.revision
        )
        same = len(set(packets)) == 1
        exact = path.read_bytes() == recovered.path.read_bytes()
        if not same or not exact or rows != [5] or decisions != ["D", "L", "D"]:
            raise ValueError("timeline experiment mismatch")
        if keep is not None:
            Timeline.recover(backup, keep, expected=t.revision)
        return {
            "status": t.status(),
            "question": "What followed the first LL?",
            "decisions": decisions,
            "changed_rows": rows,
            "identical_packets": same,
            "exact_recovery": exact,
        }

"""Synthetic separately published writes. Application work, not elapsed time."""

import json
import tempfile
import zlib
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, lineage, pages, segments, store
from experiments import block_tail as lab
from experiments.append_cost import measured
from experiments.lineage_cost import fixture, forward, space

START = {"identity": "lab", "working": "", "tasks": [], "events": []}


@contextmanager
def _cost():
    compress = zlib.compress
    with measured() as stats:

        def counted(raw, level=-1):
            stats["compression_input"] = stats.get("compression_input", 0) + len(raw)
            stats["compressions"] = stats.get("compressions", 0) + 1
            return compress(raw, level)

        with patch.object(zlib, "compress", counted):
            yield stats


def _lookup(d, root, rev, events):
    index = d / "first.alink"
    with measured() as build:
        pin = lineage.build(root, "main", index, expected=rev)
    with measured() as rebuild:
        again = lineage.build(root, "main", d / "new.alink", expected=rev)
    if pin != again or build != rebuild:
        raise AssertionError("index rebuild")
    queries = {}
    for row in range(1, len(events) + 1):
        with measured() as stats:
            result = lineage.trace(
                root, "main", index, expected=rev, index_pin=pin, row=row
            )
        family = forward(events, row)
        if result != {
            "origin": family[0]["row"],
            "latest": family[-1]["row"],
            "branch": "main",
            "revision": rev,
            "archive": "not_checked",
            "history": family,
        }:
            raise AssertionError("wrong family")
        if row in (2, 6, 56, 96):
            queries[str(row)] = stats
    return {"build": build, "rebuild": rebuild, "index_pin": pin, "queries": queries}


def _active(root, rev):
    directory = lineage._Directory(root)
    pages._open(root, "main", rev, directory)
    return [pages._page(root, b[0]) for b in directory.blocks]


def _run(d, events, width, level):
    root = d / "test.aseg"
    with _cost() as create:
        if width:
            tip = None
            rev, cp = lab._create(root, START, level=level)
        else:
            tip = Segments.create(root, START)
            rev, cp = tip.revision, tip.checkpoint
    opener = pages.open_packed if width else Segments.open
    path, exports = [], []
    append, checks = Counter(), Counter()
    closure = last = None
    view, cold = None, None
    for n in range(len(events) + 1):
        if n:
            update = {"events": [events[n - 1]]}
            with _cost() as last:
                if tip is None:
                    rev, cp = lab._record(
                        root, update, expected=rev, width=width, level=level
                    )
                else:
                    tip = tip.record(update)
                    rev, cp = tip.revision, tip.checkpoint
            if width and (n + 1) % width == 0:
                closure = last
            append.update(last)
        # Independent probes, not part of the writer. Reopen from the visible head.
        with measured() as readback:
            view = opener(root, "main", expected=rev)
        cold = readback
        if n:
            checks.update(cold)
        if view.checkpoint != cp or view.restore()["events"] != events[:n]:
            raise AssertionError("wrong prefix")
        path.append([rev, cp])
        file = d / f"{n}.asav"
        view.export(file)
        exports.append(file.read_bytes())
    if view is None or cold is None:
        raise ValueError("missing root")
    with measured() as warm:
        view.restore()
    all_files = set(root.iterdir())
    active = set(_active(root, rev) + [root / "main.head"]) if width else all_files
    arm = {
        "create": create,
        "append": dict(append),
        "last": last,
        "closure": closure,
        "after_each": dict(checks),
        "cold": cold,
        "warm": warm,
        "active": space(active),
        "inactive": space(all_files - active),
        "retained": space(all_files),
    }
    if not width:
        # The reference needs a separate packing step before lineage lookup.
        with _cost() as pack:
            pages.pack(root, "main", expected=rev)
        arm["pack"] = pack
    return {**arm, **_lookup(d, root, rev, events)}, (path, exports)


def compare(events):
    if not events:
        raise ValueError("empty study")
    arms = {}
    with tempfile.TemporaryDirectory() as tmp:
        arms["record"], reference = _run(Path(tmp), events, 0, -1)
    for width, level in [(1, -1), (4, -1), (8, -1), (16, -1), (16, 0)]:
        name = f"w{width}" if level else "w16_level0"
        with tempfile.TemporaryDirectory() as tmp:
            arms[name], actual = _run(Path(tmp), events, width, level)
        if actual != reference:
            raise AssertionError("different history or export")
    path, raw = reference
    return {
        "path": path,
        "exports": [store._digest(data) for data in raw],
        "arms": arms,
    }


def _reject(root, rev, width):
    try:
        lab._record(root, {}, expected=rev, width=width)
    except (FileNotFoundError, ValueError):
        if segments._current(root, "main") != rev:
            raise AssertionError("advanced on damaged history") from None
    else:
        raise AssertionError("bad advance")
    try:
        pages.open_packed(root, "main", expected=rev)
    except (FileNotFoundError, ValueError):
        return
    raise AssertionError("accepted damage")


def damage(events, width):
    # These fixtures have a nonempty first group and one row per update.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "bad.aseg"
        rev, _ = lab._create(root, START)
        for item in events:
            rev, _ = lab._record(root, {"events": [item]}, expected=rev, width=width)
        active = _active(root, rev)
        inactive = set(root.glob("*.apage")) - set(active)
        tested = []
        for file in active:
            wire = file.read_bytes()
            body = pages._inflate(file, pages.LIMIT)
            node, row, *_ = body.split(b"\n")
            event = json.loads(row)
            event["reason"] = "!" + event["reason"][1:]
            replacement = store._line(event)
            changed = body.replace(row + b"\n", replacement, 1)
            if (
                changed == body
                or len(changed) != len(body)
                or not changed.startswith(node + b"\n")
            ):
                raise AssertionError("bad control")
            refused = []
            for label, content in [
                ("reason", pages.MAGIC + zlib.compress(changed)),
                ("missing", None),
                ("truncated", wire[:-1]),
            ]:
                if content is None:
                    file.unlink()
                else:
                    file.write_bytes(content)
                _reject(root, rev, width)
                refused.append(label)
                file.write_bytes(wire)
                if (
                    pages.open_packed(root, "main", expected=rev).restore()["events"]
                    != events
                ):
                    raise AssertionError("failed to restore")
            tested.append({"page": file.stem, "rejected": refused, "restored": True})
        for file in inactive:
            file.unlink()
        later, _ = lab._record(root, {}, expected=rev, width=width)
        if (
            later == rev
            or pages.open_packed(root, "main", expected=later).restore()["events"]
            != events
        ):
            raise AssertionError("inactive loss")
        return {
            "active": tested,
            "inactive": len(inactive),
            "after_inactive_loss": "advanced",
        }


if __name__ == "__main__":
    print(
        json.dumps(
            {
                name: {**compare(events), "damage": damage(events, 16)}
                for name, events in [
                    ("repeat", fixture(False)),
                    ("mixed", fixture(True)),
                ]
            },
            sort_keys=True,
        )
    )

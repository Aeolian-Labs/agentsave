"""Decompose synthetic write cost. File counters, not time or physical I/O."""

import json
import os
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, lineage, pages, segments, store
from experiments.lineage_cost import costs, fixture, forward, space


@contextmanager
def measured():
    # Each file in this fixture is read completely; rows and nodes are unique.
    with costs() as stats:
        reader, manifest, sync, advance = (
            store._reader,
            store._manifest,
            os.fsync,
            segments._advance,
        )
        counts = Counter()

        def read(path):
            stream = reader(path)
            key = path.suffix[1:]
            counts[key] += 1
            counts[key + "_bytes"] += os.fstat(stream.fileno()).st_size
            return stream

        def header(*args):
            pin, data = manifest(*args)
            counts["manifests"] += 1
            counts["manifest_bytes"] += len(data)
            return pin, data

        def synced(fd):
            sync(fd)
            counts["syncs"] += 1

        def replaced(*args):
            advance(*args)
            counts["heads"] += 1

        with (
            patch.object(store, "_reader", read),
            patch.object(store, "_manifest", header),
            patch.object(os, "fsync", synced),
            patch.object(segments, "_advance", replaced),
        ):
            yield stats
        stats.update(counts)


def rebuild(tip, updates):
    """Fixture-only control: same two checks and one head; full encode per step."""
    root = tip.root
    with segments._lock(root) as fd:
        rev = segments._current(root, tip.name)
        if rev != tip.revision:
            raise AssertionError("unexpected fixture revision")
        chain, size = segments._chain(root, rev)
        state, _, _, _ = segments._materialize(root, chain)
        for update in updates:
            state = store._apply(state, update)
            rev, pin, _ = segments._append(root, chain, size, state, update)
            size += (root / (rev + ".node")).stat().st_size
            # _append uses only chain length, previous revision and parent ID.
            chain.append((rev, {"checkpoint": pin}))
        final, _ = segments._chain(root, rev)
        state, parent, _, _ = segments._materialize(root, final)
        segments._advance(segments._head(root, tip.name), rev, fd)
        return Segments(root, tip.name, rev, final[-1][1]["checkpoint"], parent, state)


def _run(d, events, mode, width):
    root = d / "lab.aseg"
    with measured() as create:
        tip = Segments.create(
            root, {"identity": "lab", "working": "", "tasks": [], "events": []}
        )
    append = Counter()
    before = Counter()
    steps = []
    for start in range(0, len(events), width):
        updates = [{"events": [e]} for e in events[start : start + width]]
        # Optional extra handle acquisition; never charge this to an existing handle.
        with measured() as opening:
            cold = Segments.open(root, "main", expected=tip.revision)
        if cold.restore() != tip.restore():
            raise AssertionError("bad prefix")
        before.update(opening)
        with measured() as step:
            if mode == "record":
                tip = tip.record(updates[0])
            elif mode == "rebuild":
                tip = rebuild(tip, updates)
            else:
                tip = tip.record_many(updates, expected=tip.revision)
        steps.append(step)
        append.update(step)
    arm = {
        "mode": mode,
        "width": width,
        "append": dict(append),
        "last": steps[-1],
        "before_calls": dict(before),
    }
    loose = space(root.iterdir())
    inventory = {p.name: p.read_bytes() for p in root.iterdir()}
    rev = tip.revision
    with measured() as verify:
        checked = Segments.open(root, "main", expected=rev)
    with measured() as warm:
        state = tip.restore()
    if state != checked.restore() or state["events"] != events:
        raise AssertionError("wrong state")
    trail, _ = segments._chain(root, rev)
    path = [[r, n["checkpoint"]] for r, n in trail]
    checked.export(d / "end.asav")
    raw = (d / "end.asav").read_bytes()
    with costs() as pack:
        pages.pack(root, "main", expected=rev)
    with costs() as packed:
        copy = pages.open_packed(root, "main", expected=rev)
    copy.export(d / "packed.asav")
    if raw != (d / "packed.asav").read_bytes():
        raise AssertionError("wrong packed export")
    directory = d / "lab.alink"
    with costs() as build:
        index = lineage.build(root, "main", directory, expected=rev)
    for row in range(1, len(events) + 1):
        answer = lineage.trace(
            root, "main", directory, expected=rev, index_pin=index, row=row
        )
        if answer["history"] != forward(events, row):
            raise AssertionError("wrong correction history")
    common = {
        "create": create,
        "loose": loose,
        "path": path,
        "cold": verify,
        "warm": warm,
        "export": store._digest(raw),
        "pack": pack,
        "packed": packed,
        "build": build,
        "index_pin": index,
    }
    return arm, common, inventory, raw


def compare(events, widths=(1, 4, 16, 112), control=16):
    arms = []
    baseline = None
    modes = [
        ("record", 1),
        *(("indexed", width) for width in widths),
        ("rebuild", control),
    ]
    for mode, width in modes:
        with tempfile.TemporaryDirectory() as tmp:
            arm, common, inventory, raw = _run(Path(tmp), events, mode, width)
            evidence = (common, inventory, raw)
        if baseline is None:
            baseline = evidence
        elif evidence != baseline:
            raise AssertionError("different archives, pins or verification work")
        arms.append(arm)
    if baseline is None:
        raise AssertionError("missing baseline")
    return {**baseline[0], "arms": arms}


if __name__ == "__main__":
    print(
        json.dumps(
            {"repeat": compare(fixture(False)), "mixed": compare(fixture(True))},
            sort_keys=True,
        )
    )

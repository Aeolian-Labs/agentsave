"""Synthetic publication study. No user-supplied paths or agent inputs."""

import json
import tempfile
from collections import Counter
from contextlib import nullcontext
from itertools import product
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, segments, store
from experiments import live_index as lab
from experiments.append_cost import measured
from experiments.lineage_cost import fixture, space

MODES = ("record", "strict", "skip")


def _control(mode):
    # Negative control, limited to this single-threaded experiment in fresh fixtures.
    if mode == "skip":
        return patch.object(lab, "_old_bytes", lambda root, entries: None)
    return nullcontext()


def _start(d, events):
    cache = d / "index.aseg"
    cache.mkdir(mode=0o700)
    start = Segments.create(
        d / "lab.aseg",
        {"identity": "lab", "working": "", "tasks": [], "events": events},
    )
    return start, cache


def _trial(d, mode, events):
    with measured() as create:
        tip, cache = _start(d, [])
    root, rev = tip.root, tip.revision
    path = [[rev, tip.checkpoint]]
    pin = None
    build = {}
    if mode != "record":
        with measured() as build:
            pin = lab._build(root, cache, rev)
    steps = []
    total = Counter(build)
    after = Counter()
    view, cold = None, None
    for k, event in enumerate(events, 1):
        update = {"events": [event]}
        with measured() as step, _control(mode):
            if mode == "record":
                tip = tip.record(update)
                rev, checkpoint = tip.revision, tip.checkpoint
            else:
                rev, checkpoint, pin = lab._step(root, cache, rev, pin, update)
        steps.append(step)
        total.update(step)
        path.append([rev, checkpoint])
        with measured() as readback:
            view = Segments.open(root, "main", expected=rev)
        cold = readback
        after.update(cold)
        if view.checkpoint != checkpoint or view.restore()["events"] != events[:k]:
            raise AssertionError("bad visible prefix")
    if view is None or cold is None:
        raise ValueError("empty study")
    with measured() as warm:
        state = view.restore()
    if state["events"] != events:
        raise AssertionError("wrong history")
    view.export(d / "end.asav")
    export = (d / "end.asav").read_bytes()
    archive = {p.name: p.read_bytes() for p in root.iterdir()}
    common = {
        "create": create,
        "path": path,
        "after_each": dict(after),
        "cold": cold,
        "warm": warm,
        "loose": space(root.iterdir()),
        "export": store._digest(export),
    }
    arm = {"mode": mode, "build": build, "total": dict(total), "last": steps[-1]}
    if mode != "record":
        fresh = d / "new.aseg"
        fresh.mkdir(mode=0o700)
        with measured() as rebuild:
            check = lab._build(root, fresh, rev)
        if check != pin or any(
            p.read_bytes() != (cache / p.name).read_bytes() for p in fresh.iterdir()
        ):
            raise AssertionError("index not reproducible")
        arm.update(
            rebuild=rebuild,
            rebuilt=space(fresh.iterdir()),
            cache=space(cache.iterdir()),
            pin=pin,
        )
    return arm, (common, archive, export)


def compare(events):
    arms = []
    reference = None
    for mode in MODES:
        with tempfile.TemporaryDirectory() as tmp:
            arm, proof = _trial(Path(tmp), mode, events)
        if reference is None:
            reference = proof
        elif proof != reference:
            raise AssertionError("different visible paths, files or exports")
        arms.append(arm)
    if reference is None:
        raise AssertionError("no baseline")
    return {**reference[0], "arms": arms}


def _fault(d, mode, kind, loss):
    a, b, c = fixture(True)[:3]
    first, cache = _start(d, [a])
    tip = first.record({"events": [b]})
    root, rev = tip.root, tip.revision
    pin = lab._build(root, cache, rev)
    key = first.revision if kind == "node" else store._digest(store._line(a))
    path = root / (key + "." + kind)
    original = path.read_bytes()
    if loss == "missing":
        path.unlink()
    else:
        # Same length; the old observation still says D, but its reason changed.
        if kind == "row":
            bad = store._line(dict(a, reason="x" * len(a["reason"])))
        else:
            bad = original.replace(b'"lab"', b'"map"')
        if bad == original or len(bad) != len(original):
            raise AssertionError("ineffective substitution")
        path.write_bytes(bad)
    change = {"events": [c]}
    returned = None
    try:
        with _control(mode):
            if mode == "record":
                returned = tip.record(change).revision
            else:
                returned = lab._step(root, cache, rev, pin, change)[0]
    except (ValueError, FileNotFoundError) as exc:
        if not isinstance(exc, FileNotFoundError) and "damaged" not in str(exc):
            raise
    actual = segments._current(root, "main")
    published = actual != rev
    if actual != (returned or rev) or published != (mode == "skip"):
        raise AssertionError("wrong publication decision")
    complete = rebuilt = True
    try:
        Segments.open(root, "main", expected=actual)
    except (ValueError, FileNotFoundError):
        complete = False
    try:
        lab._build(root, cache, actual)
    except (ValueError, FileNotFoundError):
        rebuilt = False
    # Restore exact bytes from the fixture, never from the index.
    path.write_bytes(original)
    fixed = Segments.open(root, "main", expected=actual)
    intact = fixed.restore()["events"] == ([a, b, c] if published else [a, b])
    if complete or rebuilt or not intact:
        raise AssertionError("unexpected damage control")
    return {
        "mode": mode,
        "kind": kind,
        "loss": loss,
        "published": published,
        "complete": complete,
        "rebuilt": rebuilt,
        "restored_after_repair": intact,
        "revision": actual,
    }


def damage():
    rows = []
    for args in product(MODES, ("node", "row"), ("changed", "missing")):
        with tempfile.TemporaryDirectory() as tmp:
            rows.append(_fault(Path(tmp), *args))
    return rows


if __name__ == "__main__":
    print(
        json.dumps(
            {
                "repeat": compare(fixture(False)),
                "mixed": compare(fixture(True)),
                "damage": damage(),
            },
            sort_keys=True,
        )
    )

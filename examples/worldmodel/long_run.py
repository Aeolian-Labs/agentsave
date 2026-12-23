"""2 h world @ 2 chunks/s through the Recorder: scene flush every 60 s, snapshot every 5 min, then roll to ch02.

  /usr/bin/python3 -BS examples/worldmodel/long_run.py [--root /tmp/aa-wm-long] [--hours 2]
Prints measured ms + sizes; writes chapters.json + slot.atime(.blobs) + ch02.atime.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from agentsave import Recorder, Slot, chapters, restore, verify

T0 = datetime(2040, 7, 1, tzinfo=UTC)
MODEL = {"name": "oasis-dit-1.3", "digest": "sha256:" + "ab12cd34" * 8,
         "sampler": {"steps": 4, "cfg": 1, "ctx_chunks": 8, "fps": 2, "anchor_every": 4, "height": 180, "width": 320}}


def ts(sec: float) -> str:
    return (T0 + timedelta(seconds=int(sec))).strftime("%Y-%m-%dT%H:%M:%SZ")


def frame(chunk: int) -> bytes:
    return b"WEBP" + hashlib.sha256(f"L:{chunk}".encode()).digest()[:48]  # stand-in for a 0.5 s webp


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="/tmp/aa-wm-long")
    ap.add_argument("--hours", type=float, default=2.0)
    ap.add_argument("--chunks-per-s", type=int, default=2)
    a = ap.parse_args()
    root = Path(a.root)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    slot_path = root / "slot.atime"
    chunks = int(a.hours * 3600 * a.chunks_per_s)
    scene_every = 300 * a.chunks_per_s  # one record per 5 min: replay budget = nodes x full-state size
    snap_every = 600  # label every 5 min (snapshots cost no node)

    s = Slot.create(slot_path, identity="long world", tasks=["walk"], model=MODEL)
    rec = Recorder(s, anchor_every=4, scene_every=scene_every, model=MODEL)
    x = y = 0
    flush_ms, t0 = [], time.perf_counter()
    for c in range(chunks):
        act = "fygrl"[(c * 3) % 5]
        x += {"f": 0, "y": 1, "g": 0, "r": -1, "l": 1}[act]
        y += {"f": -1, "y": 0, "g": 1, "r": 0, "l": -1}[act]
        at = ts(c / a.chunks_per_s)
        t1 = time.perf_counter()
        rec.step(act, hashlib.sha256(f"m:{c}".encode()).hexdigest()[:12], at=at,
                 frame=frame(c) if c % 4 == 0 else None, pos=f"{x},{y}", note=f"pos {x},{y}")
        if rec.n % scene_every == 0:
            flush_ms.append((time.perf_counter() - t1) * 1000)
        if rec.n % snap_every == 0:
            s.flush(snapshot=f"m{rec.n // (a.chunks_per_s * 60)}")
    rec.close("end", note="2h done")
    total = time.perf_counter() - t0
    st = s.timeline.status()
    ev = len(s.timeline.restore(full=True)["events"])

    t1 = time.perf_counter()
    ctx = s.context(8)
    ctx_ms = (time.perf_counter() - t1) * 1000
    t1 = time.perf_counter()
    warm = s.warm(8, 4096)
    warm_ms = (time.perf_counter() - t1) * 1000
    t1 = time.perf_counter()
    pin = s.export(root / "end.asav")
    export_ms = (time.perf_counter() - t1) * 1000
    t1 = time.perf_counter()
    v = verify(root / "end.asav", expected=pin)
    verify_ms = (time.perf_counter() - t1) * 1000
    t1 = time.perf_counter()
    full = restore(root / "end.asav", expected=pin, full=True)
    restore_ms = (time.perf_counter() - t1) * 1000
    t1 = time.perf_counter()
    n2 = s.roll()
    roll_ms = (time.perf_counter() - t1) * 1000
    t1 = time.perf_counter()
    again = Slot.open_latest(root, expect_model=MODEL["digest"])
    open_ms = (time.perf_counter() - t1) * 1000
    open_ok = again.pin == n2.pin and again.path == n2.path
    # keep playing 30 s into ch02
    r2 = Recorder(n2, anchor_every=4, scene_every=scene_every)
    for c in range(60):
        r2.step("f", hashlib.sha256(f"n:{c}".encode()).hexdigest()[:12], at=ts(a.hours * 3600 + c / 2),
                frame=frame(chunks + c) if c % 4 == 0 else None, pos=f"{x},{y}")
    r2.close()
    man = chapters(root)
    blobs = s.blobs
    size = lambda p: p.stat().st_size

    print(f"{a.hours:g} h @ {a.chunks_per_s}/s = {chunks} chunks -> {ev} events, {st['nodes']} nodes, "
          f"{len(list(blobs.iterdir()))} blobs, total loop {total:.1f} s")
    print(f"scene record (5 min, {scene_every} chunks): median {pct(flush_ms, .5):.1f} ms  p95 {pct(flush_ms, .95):.1f} ms  max {max(flush_ms):.1f} ms")
    print(f"context {ctx_ms:.1f} ms ({len(ctx['frames'])} frames, {len(ctx['actions'])} actions) | warm {warm_ms:.1f} ms {len(warm)} B")
    print(f"export .asav {export_ms:.0f} ms {size(root / 'end.asav')} B | verify {verify_ms:.0f} ms ({v['archive']}) | restore full {restore_ms:.0f} ms ({full['event_count']} ev)")
    print(f"roll {roll_ms:.0f} ms -> {n2.path.name} {size(n2.path)} B | open_latest {open_ms:.0f} ms (pin {'ok' if open_ok else 'MISMATCH'})")
    print(f"chapters: {[(c['n'], c['file'], c['events'], c['anchors']) for c in man['chapters']]}")
    print(f"slot.atime {size(slot_path)} B | blobs dir {sum(size(p) for p in blobs.iterdir())} B | ch02 after +30 s: {n2.summary()['events']} ev")
    return 0


if __name__ == "__main__":
    sys.exit(main())

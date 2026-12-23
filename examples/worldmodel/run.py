"""World-model save slot: 30 min of walkable video as a 60-beat scene split, one .atime + blobs.

Run: /usr/bin/python3 -BS -m examples.worldmodel.run --keep /tmp/wm
from the repo root (or `cd examples/worldmodel && python3 run.py`). No model is loaded; the frame
bytes are synthetic stand-ins for 0.5 s webp chunks so blob hashing/storage is exercised for real.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root when run as a file

from agentsave import Slot, recall, restore, verify

T0 = datetime(2040, 6, 1, tzinfo=UTC)
CHUNKS_PER_SECOND = 2
SCENE = 60          # chunks per scene = 30 s
ANCHOR_EVERY = 4    # chunks -> 5 anchors/s of play
TOTAL_CHUNKS = 3600  # 30 min


def ts(chunk: int) -> str:
    return (T0 + timedelta(seconds=chunk // CHUNKS_PER_SECOND)).strftime("%Y-%m-%dT%H:%M:%SZ")


def fake_frame(chunk: int) -> bytes:
    """Stand-in for the webp a diffusion step produced for this chunk."""
    return b"WEBP" + hashlib.sha256(f"frame:{chunk}".encode()).digest()[:48]


def main() -> int:
    keep = None
    if len(sys.argv) == 3 and sys.argv[1] == "--keep":
        keep = sys.argv[2]
        os.makedirs(keep, exist_ok=True)
        root = keep
    else:
        root = tempfile.mkdtemp(prefix="aa-worldmodel-")
    path = os.path.join(root, "slot.atime")

    s = Slot.create(path, identity="worldmodel slot", working="spawn", tasks=["explore the lighthouse"])
    x = y = 0
    rec_ms, t0 = [], time.perf_counter()
    for scene in range(TOTAL_CHUNKS // SCENE):
        for c in range(scene * SCENE, (scene + 1) * SCENE):
            i = (c * 3) % 5
            x += 1 if i in (0, 1) else (-1 if i == 2 else 0)
            y += 1 if i in (3, 4) else 0
            s.beat("fygrl"[i], hashlib.sha256(f"m:{c}".encode()).hexdigest()[:12], at=ts(c), pos=f"{x},{y}")
            if c % ANCHOR_EVERY == 0:
                s.anchor(fake_frame(c), at=ts(c))
            if c % 240 == 0 and c:
                s.beat("b", f"beat-{c}", at=ts(c), extra=[("world.beat", f"beat-{c}", "director", "scripted")])
        t1 = time.perf_counter()
        label = f"m{(scene + 1) // 2:02d}" if (scene + 1) % 10 == 0 else None
        s.scene(label, working=f"t={(scene + 1) * SCENE // CHUNKS_PER_SECOND}s pos={x},{y}")
        rec_ms.append((time.perf_counter() - t1) * 1000)
    total = time.perf_counter() - t0
    rec_ms.sort()

    slot_file = os.path.join(root, "slot.asav")
    pin = s.export(slot_file)

    def bench(fn, n):
        t1 = time.perf_counter()
        for _ in range(n):
            out = fn()
        return (time.perf_counter() - t1) / n * 1000, out

    v_ms, _ = bench(lambda: verify(slot_file, expected=pin), 10)
    r_ms, rf = bench(lambda: restore(slot_file, expected=pin, full=True), 10)
    q_ms, q = bench(lambda: recall(slot_file, "world.pos", as_of=ts(1200)), 20)
    a_ms, a = bench(lambda: recall(slot_file, "frame.anchor"), 20)
    warm = s.warm(k=8, budget=4096)
    w = json.loads(warm)

    # what-if at 10:00, 30 s alt run, back to main
    s.branch_from("m10", "whatif")
    for c in range(1200, 1260):
        s.beat("r", hashlib.sha256(f"w:{c}".encode()).hexdigest()[:12], at=ts(c), pos=f"{c},{c}")
    s.scene("whatif10", working="whatif reroute")
    wpos, evs = s.summary()["pos"], s.summary()["events"]
    s.switch("main")
    main_pos, nodes = s.summary()["pos"], s.timeline.status()["nodes"]
    s.timeline.explore(os.path.join(root, "map.html"), compare=["m10", "whatif10"])

    blobs = sum(p.stat().st_size for p in s.blobs.iterdir())
    print(f"30 min world @ {CHUNKS_PER_SECOND} chunks/s -> {rf['event_count']} events, {len(rec_ms)} scene records, {len(list(s.blobs.iterdir()))} anchor blobs")
    print(f"record(30 s scene)   median {rec_ms[len(rec_ms)//2]:.1f} ms  p95 {rec_ms[-3]:.1f} ms  total {total:.2f} s")
    print(f"verify {v_ms:.1f} ms | restore --full {r_ms:.1f} ms | recall pos@10:00 {q_ms:.2f} ms -> {q['value']} | recall anchor {a_ms:.2f} ms -> {a['value']}")
    print(f"sizes: .asav {os.path.getsize(slot_file)} B | .atime {os.path.getsize(path)} B | map.html {os.path.getsize(os.path.join(root, 'map.html'))} B | blobs {blobs} B")
    print(f"warm packet k=8: {len(warm)} B, anchors {len(w['anchors'])}, tail {len(w['tail'])}, pos {w['pos']}")
    print(f"whatif pos {wpos} ({evs} events) | main pos {main_pos} | nodes {nodes} | files in {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

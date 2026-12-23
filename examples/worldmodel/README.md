# World-model slot (walkable video)

A generative-video world (Oasis / Genie / Mirage style) has no save: the state is the rolling
context + frames + sampler noise. `Slot` stores the recipe per chunk and content-addresses the
frames. One beat = 0.5 s chunk: `input` (actions) + `seed:` in reason, `world.pos`, and every N
chunks `frame.anchor = fr:<hash16>` with the real webp bytes under `slot.atime.blobs/<hash16>`.

```sh
/usr/bin/python3 -BS examples/worldmodel/run.py          # temp dir
/usr/bin/python3 -BS examples/worldmodel/run.py --keep /tmp/wm   # keep slot, blobs, map.html
```

Measured on this machine (30 min = 3,600 chunks @ 2/s, 900 anchors, 60 scene records):

| | |
|---|---|
| slot | 8,128 events, `.asav` 1.76 MB, `.atime` 0.91 MB, `map.html` 1.58 MB |
| record one 30 s scene | median 21 ms, p95 42 ms |
| verify / `restore --full` | 73 ms / 74 ms |
| `recall world.pos --as-of 10:00` | 16 ms → `241,481` |
| warm packet `k=8, budget=4096` | 4,070 B (8 anchors + last 57 input/pos rows) |
| what-if: rewind `m10`, 30 s alt run, switch back | works, 62 nodes, main intact |

Loop shape:

```python
from agentsave import Slot
s = Slot.create("slot.atime", identity="town")            # snapshot "spawn"
for c, (actions, seed, frame) in enumerate(chunks):
    s.beat(actions, seed, at=ts(c), pos=f"{x},{y}")       # buffered
    if c % 4 == 0:
        s.anchor(frame, at=ts(c))                         # blob + fr:<hash16>
    if (c + 1) % 60 == 0:
        s.scene(f"m{(c + 1) // 120:02d}", working=f"pos={x},{y}")   # one checkpoint per 30 s
packet = s.warm(k=8, budget=4096)                         # bytes -> seed the next context
s.branch_from("m10", "whatif")                            # rewind and try the other door
```

Caps after 1.1: 32,768 events (≈ 4.5 h at 2 events/chunk, 2 chunks/s), 256 scene nodes per journal
(≈ 2 h at 30 s scenes), 64 KiB per field. Blobs are yours: 900 anchors × 100 KB webp ≈ 90 MB per
30 min, or anchor every 5 s → 36 MB. Replaying needs `restore --full` (or `s.warm()`) + the blobs.

## 2 h run (measured, `long_run.py`)

`/usr/bin/python3 -BS examples/worldmodel/long_run.py` → 14,400 chunks @2/s:

| | |
|---|---|
| shape | 32,401 ev, **26 nodes**, 3,615 anchors, loop **2.9 s** |
| scene record (5 min = 600 chunks) | median **102 ms**, p95 180 ms |
| `context(8)` / `warm(8, 4096)` | 82 ms / 76 ms → **4,069 B** |
| export `.asav` 7.03 MB | 155 ms; verify 299 ms; `restore --full` 278 ms |
| `roll()` | 208 ms → `ch02.atime` **23.8 KB** (model + 8 anchors + 35-row tail + chapter.start) |
| `open_latest(root, expect_model=…)` | 1 ms, pin ok; +30 s in ch02 → 209 ev |

Node rule: replay budget = nodes × full state (128 MiB) → 60 s scenes (120 nodes) already blow it at 2 h;
**5-min scenes = 26 nodes** fit. `/api/state` in the demo server follows the same "snapshot = label (free), scene = node" split.

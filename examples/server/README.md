# examples/server — 60 s world, 6 snaps, what-if in one loopback server

```sh
/usr/bin/python3 -BS examples/server/server.py --port 8765   # http://127.0.0.1:8765/
```

- `WorldDemo` builds 120 chunks (2/s): input + `world.pos` per chunk, `fr:` anchor every 4 chunks
  (deterministic SVG as the "webp"), flush per 4 chunks, snapshots `m20…m120`.
- Page: scrub the 30 anchors (shows `t+18s / 59s`, model pin), play (walks new chunks live), snapshot strip `⏱ m20…m120`, branch chips, `⧉ copy warm`, `rewind m20 → what-if`
  (12 alt chunks tagged WHATIF on `whatif-m20`), `walk 4 chunks`, `warm packet` (4 KB), `map.html`.
- API (all JSON, loopback only, no deps):

| | |
|---|---|
| `GET /api/state` | pin, branch, branches, snapshots, working, pos, events, `model`, `anchors: [[at, fr:…]]` |
| `GET /api/slots/demo/warm?k=8&budget=4096` | the `warm-1` packet (same bytes as `Slot.warm`) |
| `GET /api/slots/demo/blob/<ref>` | framed bytes (`image/svg+xml` here; your webp in prod) |
| `GET /api/slots/demo/map` | `explore` run tree |
| `POST /api/slots/demo/chunk` | `{actions, seed?, pos?, at?, frame?, tag?}` → beat + anchor + flush |
| `POST /api/slots/demo/branch` | `{ref: "m20", name: "alt"}` → rewind + new branch |
| `POST /api/slots/demo/switch` | `{name: "main"}` |
| `POST /api/slots/demo/whatif` | `{ref: "m20", chunks: 12}` → rewind, 12 alt beats, `snap-whatif-m20`, stay |

Measured click path (headless): load 270 ev / 30 anchors → what-if 72 ev / 8 anchors on `whatif-m20` →
switch `main` 270 ev → walk 4 → 282 ev / 34 anchors, 0 errors. Tests: `python3 -m unittest tests.test_world_server` (7).

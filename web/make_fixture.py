"""Writes web/fixture.json: beats + snapshots + expected events + expected warm packets (Python Slot is the oracle)."""
import hashlib
import json
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agentsave import Slot

T0 = datetime(2040, 6, 1, tzinfo=UTC)
ts = lambda c: (T0 + timedelta(seconds=c // 2)).strftime("%Y-%m-%dT%H:%M:%SZ")

tmp = tempfile.mkdtemp()
path = Path(tmp) / "f.atime"
MODEL = {"name": "oasis-dit-1.3", "digest": "sha256:" + "ab12cd34" * 8,
         "sampler": {"steps": 4, "cfg": 1, "ctx_chunks": 8, "fps": 2, "anchor_every": 4, "height": 180, "width": 320}}
s = Slot.create(path, identity="worldmodel slot", tasks=["explore the lighthouse"], model=MODEL)
beats, snaps = [], {}
x = y = 0
for i in range(68):
    a = "fygrl"[(i * 3) % 5]
    x += 1 if a in "fy" else (-1 if a == "g" else 0)
    y += 1 if a in "rl" else 0
    seed = hashlib.sha256(f"s:{i}".encode()).hexdigest()[:12]
    frame = (b"WEBP" + hashlib.sha256(f"F{i}".encode()).digest()[:48]) if i % 2 == 0 else None
    extra = [("world.beat", f"beat-{i}", "director", "scripted")] if i % 17 == 0 and i else []
    at = ts(i)
    s.beat(a, seed, at=at, pos=f"{x},{y}", extra=extra)
    if frame:
        s.anchor(frame, at=at)
    s.flush(working=f"beat {i} pos {x},{y}")
    if i and i % 20 == 0:
        snaps[f"m{i}"] = i
        s.flush(snapshot=f"m{i}")
    beats.append({"actions": a, "seed": seed, "at": at, "pos": f"{x},{y}", "extra": extra,
                  "anchor": frame.hex() if frame else None})

ev = s.timeline.restore(full=True)["events"]
warm = {"default": s.warm().decode(), "k2_budget560": s.warm(2, 560).decode(), "k1_budget520": s.warm(1, 520).decode()}
Path(__file__).with_name("fixture.atime").write_bytes(path.read_bytes())
st = s.timeline.status()
timeline = {"snapshots": sorted(st["snapshots"]), "branches": sorted(st["branches"]), "working": s.summary()["working"]}
s.branch_from("m20", "whatif")
s.beat("r", "w0", at="2040-06-01T00:01:40Z", pos="0,9").flush(working="whatif")
whatif_events = s.timeline.restore(full=True)["events"]
s.switch("main")
main_events = s.timeline.restore(full=True)["events"]
fx = {
    "identity": "worldmodel slot", "tasks": ["explore the lighthouse"], "beats": beats, "snapshots": snaps,
    "events": ev, "warm": warm, "whatif_events": whatif_events, "main_events": main_events, "timeline": timeline,
    "ctx": s.context(2),
}
out = Path(__file__).with_name("fixture.json")
out.write_text(json.dumps(fx, ensure_ascii=False, sort_keys=True) + "\n")
print(f"fixture: {len(beats)} beats, {len(ev)} events, {len(snaps)} snapshots -> {out} ({out.stat().st_size} B)")
print("warm default bytes:", len(fx["warm"]["default"]), "| k2/560:", len(fx["warm"]["k2_budget560"]), "| k1/520:", len(fx["warm"]["k1_budget520"]))

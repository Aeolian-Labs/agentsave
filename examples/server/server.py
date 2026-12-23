"""Tiny loopback server for the world-model slot demo: 120 chunks (60 s), m20..m120 snapshots, what-if.

  /usr/bin/python3 -BS examples/server/server.py --port 8765     ->  http://127.0.0.1:8765/
API: GET  /api/state, /api/slots/demo/warm?k=8&budget=4096, /api/slots/demo/blob/<ref>, /api/slots/demo/map
     POST /api/slots/demo/chunk {actions?,seed?,pos?,at?,frame?,tag?}, /branch {ref,name}, /switch {name},
          /whatif {ref,chunks}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root when run as a file

from agentsave import Slot

ROOT = Path(__file__).resolve().parent
T0 = datetime(2040, 6, 1, tzinfo=UTC)
REF = re.compile(r"^[0-9a-f]{16}$")
NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
ACTIONS = "fygrl"
MODEL = {"name": "oasis-dit-1.3", "digest": "sha256:" + "ab12cd34" * 8,
         "sampler": {"steps": 4, "cfg": 1, "ctx_chunks": 8, "fps": 2, "anchor_every": 4, "height": 180, "width": 320}}
STEP = {"f": (0, -1), "y": (1, 0), "g": (0, 1), "r": (-1, 0), "l": (1, -1)}


def ts(chunk: int) -> str:
    return (T0 + timedelta(seconds=chunk // 2)).strftime("%Y-%m-%dT%H:%M:%SZ")


def seed_of(tag: str, chunk: int) -> str:
    return hashlib.sha256(f"{tag}:{chunk}".encode()).hexdigest()[:12]


def make_frame(chunk: int, pos: str, tag: str = "") -> bytes:
    """Deterministic 320x180 SVG: where a real chunk would be a webp, this is the step's fingerprint."""
    hue = int(hashlib.sha256(f"{tag}:{chunk}".encode()).hexdigest()[:4], 16) % 360
    fg, bg = f"hsl({hue} 80% 62%)", f"hsl({(hue + 40) % 360} 45% 12%)"
    label = f"{tag + ' ' if tag else ''}#{chunk}"
    grid = "".join(f'<path d="M{x} 0V180"/>' for x in range(0, 321, 32)) + "".join(f'<path d="M0 {y}H320"/>' for y in range(0, 181, 30))
    cx, cy = 160 + (chunk * 37) % 120 - 60, 90 + (chunk * 23) % 80 - 40
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" viewBox="0 0 320 180">'
        f'<rect width="320" height="180" fill="{bg}"/><g stroke="{fg}" stroke-opacity=".18">{grid}</g>'
        f'<circle cx="{cx}" cy="{cy}" r="26" fill="{fg}" fill-opacity=".85"/>'
        f'<text x="10" y="26" fill="#fff" font-family="monospace" font-size="18">{label}</text>'
        f'<text x="10" y="166" fill="{fg}" font-family="monospace" font-size="13">pos {pos} seed {seed_of(tag or "main", chunk)}</text>'
        "</svg>"
    ).encode()


class WorldDemo:
    """One Slot + the demo run. Every mutating call takes the lock; one flush per chunk."""

    def __init__(self, root: Path, chunks: int = 120):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "slot.atime"
        self.lock = threading.RLock()
        self.slot = Slot.create(self.path, identity="worldmodel demo", tasks=["explore the lighthouse"], model=MODEL)
        self.x = self.y = self.c = 0
        self._build(chunks)

    def _build(self, chunks: int) -> None:
        s = self.slot
        for c in range(chunks):
            a = ACTIONS[(c * 3) % 5]
            dx, dy = STEP[a]
            self.x, self.y = self.x + dx, self.y + dy
            at, pos = ts(c), f"{self.x},{self.y}"
            s.beat(a, seed_of("main", c), at=at, pos=pos)
            if c % 4 == 0:
                s.anchor(make_frame(c, pos), at=at)
            if (c + 1) % 20 == 0 or c == chunks - 1:
                s.flush(working=f"t={c // 2 + 1}s pos {pos}")   # one record per scene (10 s here), like run.py per 30 s
            if (c + 1) % 20 == 0:
                s.flush(snapshot=f"m{c + 1}")
        self.c = chunks

    # ── reads ──
    def state(self) -> dict:
        with self.lock:
            st = self.slot.timeline.status()
            full = self.slot.timeline.restore(full=True)
            evs = full["events"]
            anchors = [[e["at"], e["value"]] for e in evs if e["topic"] == "frame.anchor"]
            snap_at = {n: (self.slot.timeline.restore(n, full=True)["events"] or [{}])[-1].get("at")
                       for n in st["snapshots"]}
            return {"id": "demo", "pin": st["id"], "branch": st["branch"], "branches": sorted(st["branches"]),
                    "t0": evs[0]["at"] if evs else None, "t1": evs[-1]["at"] if evs else None, "snap_at": snap_at,
                    "snapshots": sorted((n for n in st["snapshots"] if n != "spawn"), key=lambda s: (s.startswith("snap-"), int(s.lstrip("msnap-")) if s.lstrip("msnap-").isdigit() else 0, s)),
                    "working": full["working"],
                    "events": len(evs), "anchors": anchors, "pos": full["summary"].get("world.pos"),
                    "model": self.slot.model()}

    def warm(self, k: int, budget: int | None) -> bytes:
        with self.lock:
            return self.slot.warm(k, budget)

    def blob(self, ref: str) -> bytes:
        return self.slot.blob(ref)

    def map_html(self) -> bytes:
        out = self.root / "map.html"
        with self.lock:
            self.slot.timeline.explore(out)
        return out.read_bytes()

    # ── writes ──
    def chunk(self, b: dict) -> dict:
        actions = str(b.get("actions") or "f")[:16]
        tag = str(b.get("tag") or "")
        at = str(b.get("at") or ts(self.c))
        pos = str(b.get("pos") or f"{self.x},{self.y}")
        seed = str(b.get("seed") or seed_of(tag or "main", self.c))
        with self.lock:
            self.slot.beat(actions, seed, at=at, pos=pos)
            ref = self.slot.anchor(make_frame(self.c, pos, tag), at=at) if b.get("frame", True) else None
            self.slot.flush(working=f"t={self.c // 2 + 1}s pos {pos}")
            self.c += 1
            return {"anchor": ref, "state": self.state()}

    def branch(self, ref: str, name: str) -> dict:
        if not NAME.match(name):
            raise ValueError("bad branch name")
        with self.lock:
            self.slot.branch_from(ref, name)
            return self.state()

    def switch(self, name: str) -> dict:
        if not NAME.match(name):
            raise ValueError("bad branch name")
        with self.lock:
            self.slot.switch(name)
            return self.state()

    def whatif(self, ref: str = "m20", chunks: int = 12) -> dict:
        """Rewind to a snapshot, walk alt chunks tagged WHATIF, label the branch, stay on it."""
        if not NAME.match(ref):
            raise ValueError("bad snapshot")
        chunks = max(1, min(60, int(chunks)))
        with self.lock:
            st = self.slot.timeline.status()
            if ref not in st["snapshots"]:
                raise ValueError(f"unknown snapshot {ref}")
            base = self.slot.timeline.restore(ref, full=True)
            t0 = datetime.strptime(base["events"][-1]["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
            taken = set(st["branches"]) | set(st["snapshots"])
            name, n = f"whatif-{ref}", 2
            while name in taken or f"snap-{name}" in taken:
                name, n = f"whatif-{ref}-{n}", n + 1
            self.slot.branch_from(ref, name)
            for i in range(chunks):
                at = (t0 + timedelta(seconds=(i + 1) // 2)).strftime("%Y-%m-%dT%H:%M:%SZ")
                pos = f"w{self.x + i},{self.y - i}"
                self.slot.beat("rrrrl"[i % 5], seed_of("whatif", i), at=at, pos=pos)
                if i % 4 == 0:
                    self.slot.anchor(make_frame(i, pos, "WHATIF"), at=at)
            self.slot.scene(f"snap-{name}", working=f"whatif from {ref}: {chunks} chunks")
            return self.state()


# ── HTTP ──
PAGE = (ROOT / "index.html").read_bytes()


def make_handler(demo: WorldDemo):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, (json.dumps(obj, ensure_ascii=False) + "\n").encode())

        def do_GET(self):
            u = urlparse(self.path)
            try:
                if u.path in ("/", "/index.html"):
                    return self._send(200, PAGE, "text/html; charset=utf-8")
                if u.path == "/api/state":
                    return self._json(demo.state())
                if u.path == "/api/slots/demo/warm":
                    q = parse_qs(u.query)
                    k = max(1, min(256, int(q.get("k", ["8"])[0])))
                    budget = int(q["budget"][0]) if "budget" in q else None
                    return self._send(200, demo.warm(k, budget), "application/json")
                if u.path == "/api/slots/demo/map":
                    return self._send(200, demo.map_html(), "text/html; charset=utf-8")
                m = re.fullmatch(r"/api/slots/demo/blob/([0-9a-f]{16})", u.path)
                if m:
                    return self._send(200, demo.blob(m.group(1)), "image/svg+xml")
                return self._json({"error": "not found"}, 404)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            except FileNotFoundError:
                return self._json({"error": "no such blob"}, 404)

        def do_POST(self):
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1 << 20:
                return self._json({"error": "body too big"}, 413)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(body, dict):
                    raise TypeError("json object expected")
                if u.path == "/api/slots/demo/chunk":
                    return self._json(demo.chunk(body))
                if u.path == "/api/slots/demo/branch":
                    return self._json(demo.branch(str(body.get("ref", "m20")), str(body.get("name", ""))))
                if u.path == "/api/slots/demo/switch":
                    return self._json(demo.switch(str(body.get("name", "main"))))
                if u.path == "/api/slots/demo/whatif":
                    return self._json(demo.whatif(str(body.get("ref", "m20")), int(body.get("chunks", 12))))
                return self._json({"error": "not found"}, 404)
            except json.JSONDecodeError:
                return self._json({"error": "bad json"}, 400)
            except (ValueError, TypeError) as e:
                return self._json({"error": str(e)}, 400)

    return H


def make_server(demo: WorldDemo, port: int = 8765, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer((host, port), make_handler(demo))
    srv.daemon_threads = True
    return srv


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--root", default="/tmp/aa-wm-server")
    ap.add_argument("--chunks", type=int, default=120)
    a = ap.parse_args()
    demo = WorldDemo(Path(a.root), a.chunks)
    st = demo.state()
    srv = make_server(demo, a.port)
    print(f"http://127.0.0.1:{a.port}/  events={st['events']} anchors={len(st['anchors'])} snaps={st['snapshots']}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

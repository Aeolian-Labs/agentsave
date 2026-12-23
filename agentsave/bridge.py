"""AgentCore OpenAI-compatible bridge: prepend a bundle frame to an upstream chat server.

GET  /v1/models            -> <model-name>-<upstream model>
POST /v1/chat/completions  -> prepend the bundle system frame (+ dated evidence rows
                              for the last user message when --life is given),
                              forward to the upstream OpenAI-compatible server and
                              pass the reply through (SSE if stream was requested).

The system frame is built from the bundle's identity.json, memory-notes.md,
self/appearance.md and policy.json.  Nothing about a specific agent is hardcoded;
pass ``--mapping-tail`` to replace the closing instruction line.
"""

import argparse
import http.client
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import core, evidence, life

DEFAULT_MODEL = "agent-core"
MAPPING_TAIL = (
    "Use the bundle as your memory. If something is not in it, say you do not know. "
    "Reply in English, no disclaimers."
)


def tail_for(bundle: Path, mapping_tail=None) -> str:
    """Closing instruction line: explicit argument, else an optional bundle/tail.txt, else MAPPING_TAIL."""
    if mapping_tail is not None:
        return mapping_tail
    p = Path(bundle) / "tail.txt"
    if p.is_file():
        text = p.read_text(encoding="utf-8").strip()
        if text:
            return text
    return MAPPING_TAIL


def build_frame(bundle: Path, mapping_tail=None) -> str:
    ident = json.loads((bundle / "identity.json").read_text())
    notes = (bundle / "memory-notes.md").read_text() if (bundle / "memory-notes.md").exists() else ""
    app = (bundle / "self/appearance.md").read_text() if (bundle / "self/appearance.md").exists() else ""
    pol = json.loads((bundle / "policy.json").read_text()) if (bundle / "policy.json").exists() else {}
    hist = []
    for h in pol.get("history", []):
        ver = (pol.get("versions") or {}).get(h["id"])
        state = "accepted" + (", current" if h["id"] == pol.get("current") else "") if h.get("accepted") else "cancelled"
        hist.append(f"{h['id']} [{state}]: {ver['text'] if ver else '(text not stored)'}")
    cur = ((pol.get("versions") or {}).get(pol.get("current")) or {}).get("text", "")
    parts = [f"You are {ident['name']}. Identity card: {ident['persona']}", f"Owner: {ident['owner']}."]
    if cur:
        parts.append(f"Current answering policy ({pol['current']}): {cur}")
    if hist:
        parts.append("Policy history: " + "; ".join(hist) + ".")
    if app.strip():
        parts.append(f"Appearance notes: {app.strip()[:500]}")
    parts.append("Memory notes:\n" + notes)
    parts.append(tail_for(bundle, mapping_tail))
    return "\n".join(parts)


class Bridge:
    def __init__(self, bundle, upstream, life_bundle=None, model_name=None, mapping_tail=None):
        self.bundle = Path(bundle)
        core.verify(self.bundle)
        self.mapping_tail = mapping_tail
        self.frame = build_frame(self.bundle, mapping_tail)
        self.upstream = upstream
        u = urlparse(upstream)
        self.u_host, self.u_port = u.hostname, u.port or 80
        self.life_bundle = Path(life_bundle) if life_bundle else None
        self.model_name = model_name or DEFAULT_MODEL

    def upstream_req(self, method, path, body=None, timeout=600):
        conn = http.client.HTTPConnection(self.u_host, self.u_port, timeout=timeout)
        try:
            conn.request(method, path, body=body, headers={"Content-Type": "application/json"})
            res = conn.getresponse()
            return res.status, res.read()
        finally:
            conn.close()

    def inflate(self, payload: dict):
        msgs = list(payload.get("messages") or [])
        sys_idx = next((i for i, m in enumerate(msgs) if m.get("role") == "system"), None)
        frame = self.frame
        last_user = next((m.get("content", "") for m in reversed(msgs) if m.get("role") == "user"), "")
        if self.life_bundle and last_user:
            try:
                ctx = life.context(self.life_bundle, last_user, 10)
            except (ValueError, KeyError, OSError):
                ctx = ""
            if ctx:
                frame += "\nDated evidence rows relevant to the question.\n" + evidence.LEGEND + "\n" + ctx
        if sys_idx is not None:
            msgs[sys_idx] = {"role": "system", "content": frame + "\n\n" + str(msgs[sys_idx].get("content", ""))}
        else:
            msgs.insert(0, {"role": "system", "content": frame})
        payload = dict(payload)
        payload["messages"] = msgs
        payload["model"] = self.model_name
        if getattr(self, "think_off", True):
            payload.setdefault("chat_template_kwargs", {})
            if isinstance(payload.get("chat_template_kwargs"), dict):
                payload["chat_template_kwargs"].setdefault("enable_thinking", False)
            else:
                payload["chat_template_kwargs"] = {"enable_thinking": False}
        return payload


def make_handler(bridge: Bridge):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            return

        def _send(self, code, raw, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path.rstrip("/") in ("/v1/models", "/models"):
                d = {"object": "list", "data": [{"id": bridge.model_name, "object": "model", "created": int(time.time()), "owned_by": DEFAULT_MODEL}]}
                self._send(200, json.dumps(d).encode())
            else:
                self._send(404, b'{"error":"not found"}')

        def do_POST(self):
            if not self.path.startswith("/v1/chat/completions"):
                self._send(404, b'{"error":"not found"}')
                return
            n = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(n) or b"{}")
            want_stream = bool(payload.get("stream"))
            body = bridge.inflate(payload)
            body["stream"] = False
            st, raw = bridge.upstream_req("POST", "/v1/chat/completions", json.dumps(body).encode())
            if st != 200:
                self._send(st, raw)
                return
            d = json.loads(raw)
            d["model"] = bridge.model_name
            if not want_stream:
                self._send(200, json.dumps(d).encode())
                return
            # minimal SSE
            ch = d["choices"][0]
            chunk = {"id": d.get("id", "cc"), "object": "chat.completion.chunk", "created": d.get("created", int(time.time())),
                     "model": bridge.model_name, "choices": [{"index": 0, "delta": {"role": "assistant", "content": ch["message"].get("content", "")}, "finish_reason": ch.get("finish_reason")}]}
            sse = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode()
            self._send(200, sse, "text/event-stream")

    return H


def serve(bundle, upstream, port, life_bundle=None, model_name=None, mapping_tail=None):
    b = Bridge(bundle, upstream, life_bundle, model_name, mapping_tail)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(b))
    return srv, b


def main():
    ap = argparse.ArgumentParser(description="OpenAI-compatible bridge over an AgentCore bundle")
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--life", default=None, help="dated ledger bundle for evidence retrieval")
    ap.add_argument("--upstream", default="http://127.0.0.1:19977")
    ap.add_argument("--port", type=int, default=20010)
    ap.add_argument("--model-name", default=DEFAULT_MODEL)
    ap.add_argument("--mapping-tail", default=None, help="replacement for the closing instruction line")
    a = ap.parse_args()
    srv, b = serve(a.bundle, a.upstream, a.port, a.life, a.model_name, a.mapping_tail)
    print(f"{DEFAULT_MODEL} bridge on http://127.0.0.1:{a.port}/v1 -> {a.upstream} (model {b.model_name})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

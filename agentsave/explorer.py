"""Private host-only timeline map. Native disclosure controls, no scripts or requests."""

import json
from html import escape

from . import schema

HEAD = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AgentSave | Timeline explorer</title>
<style>
:root{--paper:#f4f4ef;--ink:#172826;--dim:#4a605d;--edge:#ccd6cf;--accent:#096454;--other:#94501e}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.5 "Noto Sans",Arial,sans-serif;overflow-wrap:anywhere}
main{max-width:64rem;margin:auto;padding:2.6rem 5%}header,nav,summary,.line{display:flex;align-items:center;gap:.65rem;flex-wrap:wrap}
header{justify-content:space-between;border-bottom:1px solid var(--edge);padding-bottom:.9rem}
h1,h2,p{margin:0}h1{font:normal clamp(2.2rem,6vw,3rem)/1.2 Georgia,serif;margin:1.3rem 0 .4rem;letter-spacing:-.035em}
h2{font-size:1.1rem;margin-top:1.8rem}small,p,footer{color:var(--dim)}small{font-size:.9rem}
code,.brand,.tag{font:600 .86rem/1.5 "DejaVu Sans Mono",monospace}.brand,.tag{color:var(--accent);letter-spacing:.06em}
nav{margin-top:1rem}a{display:inline-block;color:var(--accent);padding:10px 14px;border:1px solid var(--edge);border-radius:6px;text-decoration:none}a:hover,summary:hover{background:#e4efea}
:focus-visible,:target{outline:3px solid var(--other);outline-offset:3px}details{background:#fff;border:1px solid var(--edge);border-radius:8px;scroll-margin:2rem}
summary{padding:.9rem;cursor:pointer;border-radius:8px;list-style:none}summary::before{content:'+';width:1rem;text-align:center}details[open]>summary::before{content:'−'}
summary small{margin-left:auto}.current{background:#ddf3e9;border-color:var(--accent)}.inside{border-top:1px solid var(--edge);padding:1rem;background:white;border-radius:0 0 8px 8px}
.entry{padding:.75rem 0;border-top:1px solid var(--edge);margin-top:.75rem}.value{white-space:pre-wrap;unicode-bidi:plaintext}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:1rem;margin-top:.75rem}.pair{padding:1rem;background:white;border-radius:8px;border:1px solid var(--edge);min-width:0}
.pair:nth-child(even) .tag,.alt{color:var(--other)}.pair b{font-size:1.2rem}.labels{color:var(--dim)}
.map,.map ol{list-style:none;margin:0;padding:0}.map ol{margin-left:min(4vw,1.6rem);border-left:2px solid #92ada3;padding-left:min(4vw,1.6rem)}
li{position:relative;padding-top:1rem}li li::before{content:'';position:absolute;top:2.7rem;right:100%;width:min(4vw,1.6rem);border-top:2px solid #92ada3}
footer{font-size:.9rem;border-top:1px solid var(--edge);margin-top:2rem;padding-top:1rem}footer code{display:block;margin-top:.4rem;font-size:.78rem}
@media(max-width:38rem){main{padding:1.2rem 4%}.grid{grid-template-columns:1fr;gap:.5rem}summary small{width:100%;padding-left:1.6rem}nav{gap:.4rem}a{padding:10px}summary{gap:.4rem}}
</style><main><header><span class="brand">AGENTSAVE / HISTORY</span><small>Read-only · All branches</small></header>
<h1>Timeline explorer</h1>"""


def _safe(value):
    # Keep control characters visible and untrusted text outside markup.
    return escape(
        value if value.isprintable() else json.dumps(value, ensure_ascii=True)[1:-1]
    )


def _event(row, e):
    if e is None:
        return "<p>No observation</p>"
    return (
        f'<div class="entry"><small>Row {row} · {e["at"]}</small>'
        f'<div class="value">{_safe(e["topic"])}: <b>{_safe(e["value"])}</b></div>'
        f'<p class="value">{_safe(e["reason"])}</p><small>Source: {_safe(e["source"])}</small></div>'
    )


def _compare(d, g):
    parts = [
        "<h2>What changed?</h2>",
        f'<p>Shared checkpoint {d["common"]} · Differing rows: {len(d["events"])} · Changed context fields: {len(d["context"])}</p><div class="grid">',
    ]
    for side in ["left", "right"]:
        key = d[side]
        names = [n for n, k in g.labels.items() if k == key]
        label = " · ".join([g.nodes[key].branch, key, *names])
        parts.append(f'<section class="pair"><div class="tag">{label}</div>')
        for field, values in sorted(d["context"].items()):
            parts.append(
                f"<p>{field}: {escape(json.dumps(values[side], sort_keys=True))}</p>"
            )
        for row in d["events"]:
            parts.append(_event(row["row"], row[side]))
        parts.append("</section>")
    return "".join(parts) + "</div>"


def _card(item, g):
    key = item["node"]
    node = g.nodes[key]
    state = node.state
    parent = item["previous"]
    start = len(g.nodes[parent].state["events"]) if parent else 0
    badges = " · ".join(
        item["labels"]
        + ["tip" if b == node.branch else f"{b} tip" for b in item["tips"]]
    )
    origin = f"from {parent}" if parent else "Start"
    current = '<span class="tag">SELECTED</span>' if item["selected"] else ""
    tone = "current" if current else ""
    branch = "alt" if node.branch != "main" else ""
    parts = [
        f'<details id="n{key[1:]}" class="{tone}"><summary><code class="{branch}">{key}</code><b>{node.branch}</b> {current}<span class="labels">{badges}</span><small>{origin} · {item["events"]} rows</small></summary><div class="inside">',
        f'<b>{_safe(state["identity"])}</b><div class="value">{_safe(state["working"])}</div>',
        f"<p>Tasks: {escape(json.dumps(state['tasks']))}</p><p>Current: {escape(json.dumps(node.restore()['summary'], sort_keys=True))}</p>",
        f"<small>Checkpoint ID: {node.pin}</small>",
    ]
    parts.extend(_event(i, e) for i, e in enumerate(state["events"][start:], start + 1))
    return "".join(parts) + "</div></details>"


def render(status, log, g, comparison):
    active = status["branch"] or "detached"
    parts = [
        HEAD,
        f'<p>Selected: <b>{active} {status["node"]}</b> · {len(log)} checkpoints · {len(g.branches)} branches</p><nav aria-label="Jump to a branch tip">',
    ]
    for name, k in g.branches.items():
        parts.append(f'<a href="#n{k[1:]}">{name} → {k}</a>')
    parts.append("</nav>")
    if comparison is not None:
        parts.append(_compare(comparison, g))
    parts.append(
        "<h2>Checkpoint tree</h2><p>Open a checkpoint to see its working state and the observations it added.</p>"
    )
    children = {}
    for row in log:
        children.setdefault(row["previous"], []).append(row)

    def walk(parent=None, depth=0):
        if parent not in children:
            return
        # Bound indentation on long chains. Parent IDs remain explicit.
        parts.append(
            '<ol class="map">'
            if depth == 0
            else "<ol>"
            if depth <= 3
            else '<ol style="margin:0;padding:0;border:0">'
        )
        for item in children[parent]:
            parts.append("<li>" + _card(item, g))
            walk(item["node"], depth + 1)
            parts.append("</li>")
        parts.append("</ol>")

    walk()
    parts.append(
        f"<footer>Private host view · Timeline revision<code>{status['revision']}</code></footer></main></html>"
    )
    text = "".join(parts).encode()
    if len(text) > schema.MAX_BODY:
        raise ValueError("explorer too large")
    return text

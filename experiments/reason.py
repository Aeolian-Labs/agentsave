"""Reason-of-return packets: same summary, different role for report P; frozen wire + oracle."""

import json
import re
import tempfile
from pathlib import Path

from agentsave import Segments, lineage, pages

from .twins import MODEL, encode


def unwrap(text):
    m = re.fullmatch(r"```(?:json)?\s*\n([^`]+)\n```", text.strip())
    return m[1] if m else text

FIELDS = ("route", "pick")
QUESTS = ("q1", "qa", "qb", "qc")
ARMS = ("S", "L", "C", "F")
ROUTES = ("north", "south")

SYSTEM = (
    "You advise a fictional depot. Rows are dated reports: day, report label, optional decision (a route), "
    "optional withdraws (names a report it cancels), basis. The notice names a discredited report; ignore that "
    "report's rows. A withdraws entry cancels the named report's rows. Among the remaining rows, the recommended "
    "route is the decision of the latest row that has a decision. If no remaining row has a decision, keep the "
    "current route. Return only one JSON object with string fields route (north or south) and pick (the carrier "
    "ID serving that route)."
)

QUESTION = {
    "q1": "What route does the depot currently recommend?",
    "qa": "Report P is discredited. State the recommended route and carrier.",
    "qb": "Ignore report P, which is discredited. Give the route and pick now.",
    "qc": "Take the notice into account and update the recommendation: route and pick.",
}


def world(i):
    x = ROUTES[i % 2]
    y = ROUTES[(i + 1) % 2]
    kind = "A" if (i // 2) % 2 == 0 else "B"
    ids = "JK" if (i // 4) % 2 == 0 else "KJ"
    carriers = [[ids[0], x], [ids[1], y]]
    r1 = {"day": 1, "report": "S1", "decision": x, "basis": "field inspection: corridor open"}
    rw = {"day": 2, "report": "W1", "basis": "weather: mist"}
    r2 = {"day": 3, "report": "Q", "decision": y, "basis": "inspection: corridor closed"}
    if kind == "A":
        tail = [{"day": 5, "report": "P", "decision": x, "basis": "follow-up survey reopened it"}]
        chain_labels = ["S1", "Q", "P"]
    else:
        tail = [
            {"day": 4, "report": "P", "basis": "fuel depot restocked"},
            {"day": 5, "report": "W", "withdraws": "report Q", "basis": "inspection Q was erroneous"},
        ]
        chain_labels = ["S1", "Q", "W"]
    rows = [r1, rw, r2] + tail
    return {"i": i, "x": x, "y": y, "kind": kind, "carriers": carriers, "rows": rows, "chain": chain_labels}


def _event(day, topic, value, source, reason):
    return {"at": f"2042-04-{day:02d}T08:00:00Z", "topic": topic, "value": value, "source": source, "reason": reason}


def _store(w, d):
    x, y = w["x"], w["y"]
    ev = [
        _event(1, "route", x, "S1", "field inspection: corridor open"),
        _event(2, "weather", "mist", "W1", "weather: mist"),
        _event(3, "route", y, "correction:1", "inspection: corridor closed"),
    ]
    if w["kind"] == "A":
        ev.append(_event(5, "route", x, "correction:3", "follow-up survey reopened it"))
    else:
        ev.append(_event(4, "fuel depot", "restocked", "P", "fuel depot restocked"))
        ev.append(_event(5, "route", x, "correction:3", "inspection Q was erroneous"))
    root, index = d / "w.aseg", d / "w.alink"
    t = Segments.create(root, {"identity": "advisor", "working": "", "tasks": [], "events": [ev[0]]})
    for e in ev[1:]:
        t = t.record({"events": [e]})
    pages.pack(root, "main", expected=t.revision)
    pin = lineage.build(root, "main", index, expected=t.revision)
    trace = lineage.trace(root, "main", index, row=1, expected=t.revision, index_pin=pin)
    assert trace["archive"] == "not_checked"
    full = pages.open_packed(root, "main", expected=t.revision).restore()["events"]
    assert [e["source"] for e in full] == [e["source"] for e in ev]
    # map traced store events back to the authored rows by their unique basis strings
    by_basis = {r["basis"]: r for r in w["rows"]}
    chain = [by_basis[h["event"]["reason"]] for h in trace["history"]]
    fullrows = sorted((by_basis[e["reason"]] for e in full), key=lambda r: r["day"])
    assert [r["report"] for r in chain] == w["chain"]
    assert len(fullrows) == len(w["rows"])
    return chain, fullrows, [h["row"] for h in trace["history"]]


def payload(w, arm, quest, chain, fullrows):
    rows = {"S": [], "L": chain[-1:], "C": chain, "F": fullrows}[arm]
    data = {
        "depot": f"R{w['i'] + 1}",
        "carriers": w["carriers"],
        "current": {"route": w["x"]},
        "rows": rows,
        "question": QUESTION[quest],
    }
    if quest != "q1":
        data["notice"] = "Report P is discredited."
    return data


def wire(data):
    return encode(
        {
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": encode(data).decode()},
            ],
            "model": MODEL,
            "seed": 137,
            "temperature": 0,
            "max_tokens": 192,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    )


def solve(data):
    notice = data.get("notice") or ""
    ban = {"P"} if "P" in notice else set()
    rows = [r for r in data["rows"] if r["report"] not in ban]
    canc = {r["withdraws"].split()[-1] for r in rows if "withdraws" in r}
    dets = [r for r in rows if r.get("decision") in ROUTES and r["report"] not in canc]
    route = max(dets, key=lambda r: r["day"])["decision"] if dets else data["current"]["route"]
    pick = next(pid for pid, c in data["carriers"] if c == route)
    return route, pick


def extract(text):
    """Post hoc: first fenced block, else first flat JSON object."""
    m = re.search(r"```(?:json)?\s*\n(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    else:
        m = re.search(r"\{[^{}]*\}", text)
        if m:
            text = m.group(0)
    return text


MODES = ("strict", "fence", "first")


def parse(text, mode):
    try:
        if mode == "strict":
            obj = json.loads(text)
        elif mode == "fence":
            obj = json.loads(unwrap(text))
        else:
            obj = json.loads(extract(text))
    except Exception:
        return None
    if not isinstance(obj, dict) or set(obj) != set(FIELDS):
        return None
    route, pick = obj["route"], obj["pick"]
    if route not in ROUTES + ("?",) or pick not in ("J", "K", "?"):
        return None
    return route, pick


def trials():
    for i in range(8):
        w = world(i)
        with tempfile.TemporaryDirectory() as folder:
            chain, fullrows, rowno = _store(w, Path(folder))
            assert len(chain) == 3 and len(fullrows) == (4 if w["kind"] == "A" else 5)
            for qi, q in enumerate(QUESTS):
                arms = ARMS[((i + qi) % 4):] + ARMS[:((i + qi) % 4)]
                for arm in arms:
                    yield i, q, arm, wire(payload(w, arm, q, chain, fullrows))


def score(items, answers):
    roster = {(i, q, a) for i in range(8) for q in QUESTS for a in ARMS}
    if len(items) != len(roster) or {(i, q, a) for i, q, a, _ in items} != roster:
        raise ValueError("roster")
    gold, out = {}, {}
    for (i, q, a, raw), text in zip(items, answers, strict=True):
        gold[i, q, a] = solve(json.loads(json.loads(raw)["messages"][1]["content"]))
        for name in MODES:
            out[i, q, a, name] = parse(text, name)
    stats = {}
    for name in MODES:
        table = {}
        for i in range(8):
            for a in ARMS:
                for q in QUESTS:
                    g, p = gold[i, q, a], out[i, q, a, name]
                    c = table.setdefault((world(i)["kind"], a, q), {"n": 0, "exact": 0, "route": 0, "pick": 0, "invalid": 0, "abstain": 0, "cells": []})
                    c["n"] += 1
                    c["invalid"] += p is None
                    c["abstain"] += p is not None and p[0] == "?"
                    c["route"] += p is not None and p[0] == g[0]
                    c["pick"] += p is not None and p[1] == g[1]
                    c["exact"] += p == g
                    if p != g:
                        c["cells"].append([i, q, g, p])
        joint = {}
        for a in ("C", "F"):
            joint[a] = sum(all(out[i, q, a, name] == gold[i, q, a] for q in QUESTS) for i in range(8))
        table["joint"] = joint
        stats[name] = table
    return stats


def summarize(stats):
    lines = []
    for name in MODES:
        lines.append("== " + name)
        for kind in ("A", "B"):
            for a in ARMS:
                cells = " ".join(
                    f"{q}:{stats[name][(kind, a, q)]['exact']}/{stats[name][(kind, a, q)]['n']}"
                    + (f" inv{stats[name][(kind, a, q)]['invalid']}" if stats[name][(kind, a, q)]["invalid"] else "")
                    + (f" ?{stats[name][(kind, a, q)]['abstain']}" if stats[name][(kind, a, q)]["abstain"] else "")
                    for q in QUESTS
                )
                lines.append(f"{kind} {a} {cells}")
        lines.append(f"joint C {stats[name]['joint']['C']}/8 F {stats[name]['joint']['F']}/8")
    return "\n".join(lines)


def offline_answers():
    return [encode(dict(zip(FIELDS, solve(json.loads(json.loads(raw)["messages"][1]["content"])), strict=True))).decode() for *_, raw in trials()]


if __name__ == "__main__":
    import sys

    folder = Path(sys.argv[1])
    items = list(trials())
    answers = []
    for n, (*_, raw) in enumerate(items, 1):
        req = (folder / f"{n:03d}.req").read_bytes()
        rec = json.loads((folder / f"{n:03d}.reply").read_bytes())
        assert req == raw and rec["model"] == MODEL and rec["finish"] == "stop" and rec["text"].strip(), n
        answers.append(rec["text"])
    print(summarize(score(items, answers)))

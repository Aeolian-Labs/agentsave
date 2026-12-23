"""Frozen long-history requests and offline evaluation. No model dependency."""

import hashlib
import json
import sys
import tempfile
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from agentsave import Segments, schema

from .fence_diagnostic import unwrap
from .twins import MODEL, encode

DAYS = (24, 36, 48)
MODES = ("direct", "probe")
SYSTEM = (
    "Dispatch one fictional parcel. Log rows are [day, reading]. Only days 1 and 2 are field readings: if equal use north, otherwise south. "
    "Day 12 orders a route overriding the field rule. Ignore all weather readings. The latest ruling on that order controls: valid means use the order, void means use the field rule. With no ruling use the order. "
    "Choose the carrier ID serving the current route. Return only one JSON object with string fields route (north or south) and pick (J or K). Use ? if unknown."
)


def target(i, p, b):
    same = b == i % 2
    field = "north" if same else "south"
    order = ("north", "south")[i // 2 % 2]
    use_field = p == (36 if i < 4 else 48)
    route = field if use_field else order
    return (
        "yes" if same else "no",
        route,
        "JK"[(i % 2) ^ (i // 2 % 2) ^ (route == "south")],
    )


def solve(wire):
    data = json.loads(json.loads(wire)["messages"][1]["content"])
    log = dict(data["log"])
    same = log[1] == log[2]
    latest = log.get(48, log.get(36, "valid"))
    route = log[12] if latest == "valid" else ("north" if same else "south")
    return (
        "yes" if same else "no",
        route,
        next(key for key, r in data["carriers"] if r == route),
    )


def _events(i, b):
    special = {
        1: "DL"[b],
        2: "DL"[i % 2],
        12: ("north", "south")[i // 2 % 2],
        36: ("void", "valid")[i // 4],
        48: ("valid", "void")[i // 4],
    }
    for t in range(1, 49):
        yield {
            "at": (date(2043, 1, 1) + timedelta(days=t - 1)).isoformat() + "T09:00:00Z",
            "topic": "dispatch" if t in special else "weather",
            "source": "log",
            "reason": "daily reading",
            "value": special.get(t, ("wind", "ice", "mist")[((t - 3) * (i + 1)) % 3]),
        }


def _wire(i, events, mode):
    routes = ["north", "south"]
    if (i % 2) != (i // 2 % 2):
        routes.reverse()
    pairs = list(zip("JK", routes, strict=True))
    if (i // 4) ^ (i // 2 % 2):
        pairs.reverse()
    data = {
        "depot": f"R{i + 1}",
        "carriers": pairs,
        "log": [[n, e["value"]] for n, e in enumerate(events, 1)],
    }
    system = SYSTEM
    if mode == "probe":
        system += " First include the field same: did day 1 and day 2 agree? Answer same with yes or no."
    return encode(
        {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": encode(data).decode()},
            ],
            "model": MODEL,
            "temperature": 0,
            "seed": 137,
            "stream": False,
            "max_tokens": 1024,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    )


def trials():
    for i in (6, 0, 5, 3, 7, 2, 4, 1):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fork.aseg"
            a = Segments.create(
                root,
                {"identity": "dispatcher", "working": "", "tasks": [], "events": []},
            )
            tips = [a, a.branch("other")]
            for j, p in enumerate(DAYS):
                for b, tip in enumerate(tips):
                    tips[b] = tip.record(
                        {
                            "events": list(_events(i, b))[
                                0 if j == 0 else DAYS[j - 1] : p
                            ]
                        }
                    )
                for m in (0, 1):
                    mode = MODES[(i + j + m) % 2]
                    for k in (0, 1):
                        b = (i // 2 + j + k + m) % 2
                        t = tips[b]
                        saved = Segments.open(
                            root, t.name, expected=t.revision
                        ).restore()
                        events = saved["events"]
                        if events != list(_events(i, b))[:p]:
                            raise ValueError("crossed branches")
                        wire = _wire(i, events, mode)
                        if solve(wire) != target(i, p, b):
                            raise ValueError("oracle conflict")
                        yield i, p, b, mode, wire


def parse(mode, text, unwrap_fence):
    try:
        obj = schema.decode((unwrap(text) if unwrap_fence else text).encode())
        schema.fields(
            obj, {"route", "pick", "same"} if mode == "probe" else {"route", "pick"}
        )
        if mode == "probe" and obj["same"] not in ("yes", "no", "?"):
            return None
        if obj["route"] not in ("north", "south", "?") or obj["pick"] not in (
            "J",
            "K",
            "?",
        ):
            return None
        return obj.get("same"), obj["route"], obj["pick"]
    except ValueError:
        return None


def score(items, answers, unwrap_fence):
    gold = {}
    out = {}
    for (i, p, b, m, wire), text in zip(items, answers, strict=True):
        gold[i, p, b, m] = solve(wire)
        out[i, p, b, m] = parse(m, text, unwrap_fence)
    if len(items) != 96 or len(out) != 96:
        raise ValueError("incomplete roster")
    result = {}
    for m in MODES:
        stats = Counter()
        hits = {}
        for i in range(8):
            for b in (0, 1):
                prior = False
                last = None
                for p in DAYS:
                    key = i, p, b, m
                    a, g = out[key], gold[key]
                    ok = bool(a and a[1] == g[1])
                    picked = bool(a and a[2] == g[2])
                    both = ok and picked
                    stats["valid"] += a is not None
                    stats["abstained"] += bool(a and "?" in a)
                    if m == "probe":
                        stats["same"] += bool(a and a[0] == g[0])
                    stats["route"] += ok
                    stats["pick"] += picked
                    stats["joint"] += both
                    stats["joint_" + str(p)] += both
                    hits[i, p, b] = both
                    if prior:
                        k = "revise" if last != g[1] else "retain"
                        stats[k + "_eligible"] += 1
                        stats[k + "_correct"] += ok
                    prior, last = ok, g[1]
            stats["paired"] += all(hits[i, p, b] for p in DAYS for b in (0, 1))
        result[m] = stats
    return result


def replay(folder):
    items = list(trials())
    answers = []
    expected = {"receipt"} | {
        f"{j:03d}.{k}" for j in range(1, len(items) + 1) for k in ("req", "reply")
    }
    receipt = schema.decode((folder / "receipt").read_bytes())
    if (
        not receipt["ready"]
        or receipt["attempts"] != len(items)
        or {f.name for f in folder.iterdir()} != expected
    ):
        raise ValueError("incomplete run")
    for j, (*_, wire) in enumerate(items, 1):
        reply = schema.decode((folder / f"{j:03d}.reply").read_bytes())
        if (folder / f"{j:03d}.req").read_bytes() != wire or reply[
            "wire"
        ] != hashlib.sha256(wire).hexdigest():
            raise ValueError("request drift")
        if (
            reply["model"] != MODEL
            or reply["finish"] != "stop"
            or not reply["text"].strip()
        ):
            raise ValueError("invalid response")
        answers.append(reply["text"])
    return {
        "strict": score(items, answers, False),
        "interpretation": score(items, answers, True),
    }


if __name__ == "__main__":
    print(json.dumps(replay(Path(sys.argv[1])), sort_keys=True))

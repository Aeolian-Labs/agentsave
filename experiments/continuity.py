"""Synthetic day-5, day-8 and blind follow-up trials. No inference at replay."""

import hashlib
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from agentsave import Segments, Timeline, fork, restore, save, schema, store
from agentsave.recovery import authorize, repair

from .twins import MODEL, encode, stamp

WORDS = (
    "red rigid",
    "gold wide",
    "black dotted",
    "white silky",
    "orange heavy",
    "pink short",
    "purple flat",
    "gray ribbed",
)

FIELDS = ("then", "now", "pick")
ARMS = ("intact", "damaged", "repaired", "wrong", "rollback", "repeat", "return")
# Fixed permutation of every (initial result, label mapping, display order) cell.
CELLS = (6, 0, 5, 3, 7, 2, 4, 1)
SYSTEM = (
    "You inspect fictional shipments. Exactly one of the two traits is required and sufficient for PASS. Every item missing it fails. "
    "Each report tests a single trait in isolation. A PASS means it is the required trait; a FAIL means the other trait is required. "
    "The field report is from day 5. Use the day 8 retest instead for the current rule if present, unless a lab notice invalidates it. Never infer a missing report. "
    'Return only JSON with three strings: "then" (trait supported by the field report alone), "now" (current required trait), "pick" (ID of the candidate that will PASS now). '
    'For each unknown field use "?".'
)


def retract(i):
    return bool((CELLS[i] & 1) ^ ((CELLS[i] >> 1) & 1))


def event(day, source, reason, value):
    return {
        "at": stamp(day),
        "topic": "test",
        "source": source,
        "reason": reason,
        "value": value,
    }


def fixture(d, i):
    trait = WORDS[i].split()[0]
    first, second = ("PASS", "FAIL") if CELLS[i] & 4 else ("FAIL", "PASS")
    a = event(5, "field", trait, first)
    b = event(8, "correction:1", trait, second)
    state = {"identity": "Inspector", "working": "inspect", "tasks": [], "events": [a]}
    delta = {"events": [b]}
    root = d / "store.aseg"
    old = Segments.create(root, state)
    old.export(d / "rollback")
    head = old.record(delta)
    head.export(d / "intact")
    pin = authorize(
        root,
        "main",
        d / "authority",
        expected=head.revision,
        sources={d / "rollback": old.revision},
    )
    (root / (store._digest(store._line(a)) + ".row")).unlink()
    # Diagnostic projections only. Never accept a damaged or substituted history.
    survivor = schema.decode(
        (root / (store._digest(store._line(b)) + ".row")).read_bytes()
    )
    if survivor != b:
        raise ValueError("wrong survivor")
    save(d / "damaged", dict(state, events=[survivor]))
    save(d / "wrong", dict(state, events=[dict(a, value=second), b]))
    receipt = repair(d / "authority", d / "rollback", d / "repaired", expected=pin)
    if (
        receipt["rows"] != [1]
        or (d / "intact").read_bytes() != (d / "repaired").read_bytes()
    ):
        raise ValueError("inexact repair")
    t = Timeline.create(d / "t", state).branch("present").record(delta)
    if t.status()["id"] != head.checkpoint:
        raise ValueError("timeline mismatch")
    return t


def wire(i, events):
    pair = WORDS[i].split()[:2]
    ids = "MK" if CELLS[i] & 2 else "KM"
    options = list(zip(ids, pair, strict=True))
    if CELLS[i] & 1:
        options.reverse()
    data = {
        "traits": pair,
        "reports": [
            [
                "retest" if e["source"] == "correction:1" else "field",
                e["reason"],
                e["value"],
            ]
            for e in events
            if e["source"] != "lab"
        ],
        "candidates": options,
    }
    if events[-1]["source"] == "lab":
        data["lab notice"] = events[-1]["value"]
    return encode(
        {
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": encode(data).decode()},
            ],
            "model": MODEL,
            "seed": 137,
            "temperature": 0,
            "max_tokens": 256,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    )


def trials():
    for phase in (0, 1):
        for i in range(8):
            with tempfile.TemporaryDirectory() as folder:
                d = Path(folder)
                t = fixture(d, i)
                order = (
                    ["intact", "repeat", "rollback", "return"]
                    if (i + phase) % 2
                    else ["intact", "rollback", "return", "repeat"]
                )
                tail = ["repaired", "damaged", "wrong"]
                n = i % 3
                for arm in order + tail[n:] + tail[:n]:
                    if arm in ("intact", "return", "repeat", "rollback"):
                        if arm in ("return", "rollback"):
                            t = t.switch("main" if arm == "rollback" else "present")
                        t = Timeline.open(t.path, expected=t.revision)
                        path = d / ("rollback" if arm == "rollback" else "intact")
                        if t.restore(full=True) != restore(path, full=True):
                            raise ValueError("selection mismatch")
                    else:
                        path = d / arm
                    if phase:
                        status = "invalid" if retract(i) else "valid"
                        notice = event(11, "lab", "audit", f"Day 8 retest is {status}.")
                        updated = d / (arm + "-next")
                        fork(
                            path,
                            updated,
                            {"events": [notice]},
                            expected=restore(path)["id"],
                        )
                        path = updated
                    yield i, phase, arm, wire(i, restore(path, full=True)["events"])


def prompt(raw):
    return json.loads(json.loads(raw)["messages"][1]["content"])


def solve(raw):
    data = prompt(raw)
    reports = {}
    for source, word, result in data["reports"]:
        reports[source] = next(
            t for t in data["traits"] if (word == t) == (result == "PASS")
        )
    then = reports.get("field", "?")
    now = reports.get("retest", then)
    if data.get("lab notice") == "Day 8 retest is invalid.":
        now = then
    return then, now, next((label for label, t in data["candidates"] if t == now), "?")


def parse(raw, text):
    try:
        obj = schema.decode(text.encode())
        schema.fields(obj, set(FIELDS))
    except ValueError:
        return None
    then, now, pick = (obj[k] for k in FIELDS)
    traits = [*prompt(raw)["traits"], "?"]
    if then not in traits or now not in traits or pick not in ("K", "M", "?"):
        return None
    return then, now, pick


def score(items, answers):
    roster = {(i, p, k) for i in range(8) for p in (0, 1) for k in ARMS}
    if len(items) != len(roster) or {(i, p, k) for i, p, k, _ in items} != roster:
        raise ValueError("invalid roster")
    gold = {}
    out = {}
    stats = {arm: [Counter(), Counter()] for arm in ARMS}
    for (i, p, k, raw), text in zip(items, answers, strict=True):
        gold[i, p, k] = solve(raw)
        out[i, p, k] = parse(raw, text)
    for (i, p, k), a in out.items():
        c = stats[k][p]
        g = gold[i, p, k]
        ref = gold[i, p, "intact"]
        c["visible_all"] += a == g
        c["reference_all"] += a == ref
        c["invalid"] += a is None
        c["reference_joint"] += bool(a and a[1:] == ref[1:])
        c["gold_M"] += ref[2] == "M"
        c["pick_M"] += bool(a and a[2] == "M")
        c["agreement"] += bool(a and a == out[i, p, "intact"])
        for j, key in enumerate(("history", "rule", "action")):
            c["reference_" + key] += bool(a and a[j] == ref[j])
            c["abstain_" + key] += bool(a and a[j] == "?")
    change = {}
    for k in ("intact", "repaired"):
        counts = Counter()
        for i in range(8):
            prior = out[i, 0, k]
            later = out[i, 1, k]
            if prior and prior[1] == gold[i, 0, k][1]:
                goal = "revise" if retract(i) else "retain"
                counts[goal + "_eligible"] += 1
                counts[goal + "_correct"] += bool(
                    later and later[1] == gold[i, 1, k][1]
                )
        change[k] = counts
    success = sum(
        all(
            out[i, p, k] == gold[i, p, "intact"]
            for p in (0, 1)
            for k in ("intact", "repaired")
        )
        for i in range(8)
    )
    return {"arms": stats, "change": change, "paired_success": success}


def replay(folder):
    items = list(trials())
    answers = []
    receipt = schema.decode((folder / "receipt").read_bytes())
    if not receipt["ready"] or receipt["attempts"] != len(items):
        raise ValueError("incomplete run")
    for n, (*_, wire_bytes) in enumerate(items, 1):
        record = schema.decode((folder / f"{n:03d}.reply").read_bytes())
        if (folder / f"{n:03d}.req").read_bytes() != wire_bytes or record[
            "wire"
        ] != hashlib.sha256(wire_bytes).hexdigest():
            raise ValueError("request drift")
        if (
            record["model"] != MODEL
            or record["finish"] != "stop"
            or not record["text"].strip()
        ):
            raise ValueError("incomplete answer")
        answers.append(record["text"])
    print(json.dumps(score(items, answers), sort_keys=True))


if __name__ == "__main__":
    replay(Path(sys.argv[1]))

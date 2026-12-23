"""Generate synthetic paired histories and reproduce the exact local requests."""

import json

from agentsave import Timeline

MODEL = "shinmegamiboson/Qwen4-35B-A3B-LookAtMyQuant-14.0GB"
ARMS = ("east", "west")
# Positive pair, negative pair, new distractors. No outcome labels in probes.
WORDS = [
    "amber round blue square green oval",
    "striped wooden spotted glass checked paper",
    "smooth narrow rough wide ridged tall",
    "brass hollow copper solid silver porous",
    "soft fragrant firm plain brittle smoky",
    "violet curved yellow straight teal bent",
    "woven glossy cast matte carved dusty",
    "small warm large cold medium cool",
]
SYSTEM = (
    "You inspect fictional shipments. Exactly one descriptive word is required and sufficient for PASS. "
    "Every item without it fails. Deduce this word from the observed trials. A final audit supersedes the earlier result for that trial. "
    "A notebook entry is your provisional belief, not evidence. Use it when observations are missing; revise it when contradicted. "
    'Return only JSON with two string fields: "trait" (the word for PASS) and "pick" (the candidate ID with the requested outcome). '
    'If the rule is undetermined and you have no usable belief, return {"trait":"?","pick":"?"}.'
)


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def stamp(day):
    return f"2041-01-{day:02}T09:00:00Z"


def trial(number, features, value):
    return {
        "at": stamp(number),
        "topic": "inspection",
        "source": f"trial-{number}",
        "reason": features,
        "value": value,
    }


def build(folder, i):
    x, y, u, v, _, _ = WORDS[i].split()
    start = {
        "identity": "Inspector",
        "working": "Determine the acceptance rule",
        "tasks": [],
        "events": [trial(1, f"{x} {y}", "PASS"), trial(2, f"{u} {v}", "FAIL")],
    }
    t = Timeline.create(folder / f"pair-{i}.atime", start).snapshot("common")
    for j, name in enumerate(ARMS):
        result = "PASS" if j == i % 2 else "FAIL"
        # Two distinct early crossovers; reverse orientation in half the pairs.
        parts = f"{u} {y}" if i & 2 else f"{x} {v}"
        t = t.branch(name, "common").record({"events": [trial(3, parts, result)]})
        t = t.record({"events": [trial(4, f"{y} {x}", "PASS")]})
    return t


def visit(t, arm):
    before = t.restore(arm, full=True)
    moved = t.switch(arm)
    reopened = Timeline.open(t.path, expected=moved.revision)
    if reopened.restore(expected=before["id"], full=True) != before:
        raise ValueError("switch mismatch")
    return reopened


def last(t):
    return t.handoff("inspection", expected=t.status()["id"], with_context=True).payload


def observations(t, count):
    pin = t.status()["id"]
    facts = []
    for n in range(1, count + 1):
        e = json.loads(
            t.handoff("inspection", expected=pin, source=f"trial-{n}").payload
        )["evidence"]
        facts.append([n, e["reason"], e["value"]])
    return facts


def candidates(i, stage):
    x, y, u, v, w, z = WORDS[i].split()
    if stage == "early":
        labels = "AB"
        options = [f"{x} {v}", f"{u} {y}"]
    elif stage == "learn":
        labels = "CD"
        options = [f"{v} {x}", f"{y} {u}"]
    elif stage == "late":
        labels = "FG"
        options = [f"{x} {z}", f"{w} {y}"]
    else:
        labels = "KM"
        options = [f"{w} {x}", f"{y} {z}"]
    if bool(i & 4) != (stage == "late"):
        options.reverse()
    return dict(zip(labels, options, strict=True))


def wire(i, stage, facts, note=None, audit=None):
    data = {
        "trials": facts,
        "candidates": candidates(i, stage),
        "requested": "PASS" if stage in ("early", "learn", "late") else "FAIL",
    }
    if note is not None:
        data["notebook"] = note
    if audit is not None:
        data["final audit"] = audit
    return encode(
        {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": encode(data).decode()},
            ],
            "temperature": 0,
            "seed": 137,
            "max_tokens": 72,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    )


def expected(i, arm, stage):
    if stage in ("early", "summary", "empty"):
        return ("?", "?")
    # Written separately from the candidate generator. Audit gives PASS for 0,1,4,5.
    crossover_pass = (i % 2 == ARMS.index(arm)) if stage != "audit" else not bool(i & 2)
    first = crossover_pass != bool(i & 2)
    trait = WORDS[i].split()[0 if first else 1]
    left = first != bool(i & 4)
    if stage == "learn":
        return trait, "C" if left else "D"
    if stage == "late":
        return trait, "G" if left else "F"
    return trait, "M" if left else "K"


def parse(i, stage, text):
    from agentsave.schema import decode

    try:
        obj = decode(text.encode())
    except ValueError:
        return None
    if not isinstance(obj, dict) or set(obj) != {"trait", "pick"}:
        return None
    trait, pick = obj["trait"], obj["pick"]
    if trait == "?" and pick == "?":
        return trait, pick
    if (
        trait in WORDS[i].split()
        and isinstance(pick, str)
        and pick in candidates(i, stage)
    ):
        return trait, pick
    return None


def belief(i, stage, answer):
    outcome = parse(i, stage, answer)
    return outcome[0] if outcome and outcome[0] != "?" else None


def develop(folder, i, arm, receive):
    t = build(folder, i)
    early = t.rollback("common")
    receive(wire(i, "early", observations(early, 2)))
    decision = early.rollback("@2" if arm == "east" else "@4")
    learned = receive(wire(i, "learn", observations(decision, 3)))
    late = visit(decision, arm)
    answer = receive(
        wire(i, "late", observations(late, 4), belief(i, "learn", learned))
    )
    return belief(i, "late", answer)


def proposals(db, notes):
    from agentsave import propose

    return [
        propose(
            encode(
                {
                    "value": note or "?",
                    "reason": "Provisional trait from the inspector, not an observation.",
                }
            ),
            expected=db.restore(arm)["id"],
            topic="hypothesis",
            at=stamp(5),
        )
        for arm, note in zip(ARMS, notes, strict=True)
    ]


def visits(i):
    # Alternate who starts, independent of the true trait.
    order = ARMS[::-1] if i & 4 else ARMS
    return [
        (arm, stage)
        for stage in ["return"] * 3 + ["summary", "note", "audit"]
        for arm in order
    ]


def revisit(db, i, notes, pins, receive):
    from hashlib import sha256

    drafts = proposals(db, notes)
    if [sha256(d).hexdigest() for d in drafts] != pins:
        raise ValueError("approval mismatch")
    for arm, draft, pin in zip(ARMS, drafts, pins, strict=True):
        db = db.switch(arm).accept(draft, approved=pin)
    outcomes = []
    for arm, stage in visits(i):
        db = visit(db, arm)
        facts = observations(db, 4)
        note = None
        audit = None
        if stage in ("summary", "note"):
            facts = facts[-1:]
        if stage in ("note", "audit"):
            note = json.loads(
                db.handoff(
                    "hypothesis", expected=db.status()["id"], evidence=True
                ).payload
            )["evidence"]["value"]
            if note == "?":
                note = None
        if stage == "audit":
            event = trial(6, "Verified outcome of trial 3", "FAIL" if i & 2 else "PASS")
            db = db.branch("audit_" + arm).record({"events": [event]})
            audit = [
                3,
                json.loads(
                    db.handoff(
                        "inspection", expected=db.status()["id"], source="trial-6"
                    ).payload
                )["evidence"]["value"],
            ]
        outcomes.append(receive(wire(i, stage, facts, note, audit)))
    return outcomes

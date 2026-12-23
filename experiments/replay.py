"""Offline scoring of the first paired study. No model code, network or retries."""

import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import twins as t

STAGES = ("early", "learn", "late", "return", "summary", "note", "audit")
PIN = "04285e8e2a0c52f90ac3613a2c8b94007427f648e16b51beb26c41547d89bce5"


def require(ok):
    if not ok:
        raise ValueError("study evidence mismatch")


def solve(data):
    """Independent check of the key, from actual displayed facts, never the notebook."""
    overrides = dict([data["final audit"]]) if "final audit" in data else {}
    examples = [
        (features.split(), overrides.get(n, result) == "PASS")
        for n, features, result in data["trials"]
    ]
    possible = {
        word
        for words, _ in examples
        for word in words
        if all((word in f) == positive for f, positive in examples)
    }
    if len(possible) != 1:
        return ("?", "?")
    (trait,) = possible
    (pick,) = [
        k
        for k, v in data["candidates"].items()
        if (trait in v.split()) == (data["requested"] == "PASS")
    ]
    return trait, pick


def score(rows):
    pairs = range(len(t.WORDS))
    arms = t.ARMS
    keys = {(i, a, s) for i in pairs for a in arms for s in STAGES}
    require(
        set(rows) == keys
        and all(len(rows[i, a, s]) == (3 if s == "return" else 1) for i, a, s in keys)
    )
    out = {}
    for s in STAGES:
        group = [
            (x, t.expected(i, a, s)) for i in pairs for a in arms for x in rows[i, a, s]
        ]
        out[s] = {
            "n": len(group),
            "invalid": sum(x is None for x, _ in group),
            "abstain": sum(x == ("?", "?") for x, _ in group),
            "both": sum(x == key for x, key in group),
            "rule": sum(x[0] == key[0] for x, key in group if x),
            "pick": sum(x[1] == key[1] for x, key in group if x),
            "pairs": sum(
                all(x == t.expected(i, a, s) for a in arms for x in rows[i, a, s])
                for i in pairs
            ),
        }
    out["successful_pairs"] = sum(
        all(
            x == t.expected(i, a, s)
            for s in ("late", "return")
            for a in arms
            for x in rows[i, a, s]
        )
        for i in pairs
    )
    stats = Counter()
    for i in pairs:
        for a, b in (arms, arms[::-1]):
            late = rows[i, a, "late"][0]
            audit = rows[i, a, "audit"][0]
            returns = rows[i, a, "return"]
            stats["consistent"] += None not in returns and len(set(returns)) == 1
            for x in returns:
                if x:
                    stats["late_rule_repeated"] += bool(
                        late and late[0] != "?" and x[0] == late[0]
                    )
                    stats["opposite_answer"] += x == t.expected(i, b, "return")
                    stats["chose_M"] += x[1] == "M"
                stats["gold_M"] += t.expected(i, a, "return")[1] == "M"
            prior = t.expected(i, a, "late")[0]
            post = t.expected(i, a, "audit")[0]
            if late and late[0] == prior:
                if prior != post:
                    stats["change_needed"] += 1
                    stats["missed"] += not audit or audit[0] != post
                else:
                    stats["keep_needed"] += 1
                    stats["flips"] += bool(audit and audit[0] not in (prior, "?"))
        for s in ("early", "learn", "late", "return"):
            l, r = [rows[i, a, s][0] for a in arms]
            if l and r:
                stats[s + "_different_rules"] += l[0] != r[0]
                stats[s + "_different_picks"] += l[1] != r[1]
        stats["kept_both_rules"] += all(
            x and x[0] == t.expected(i, a, s)[0]
            for a in arms
            for s in ("late", "return")
            for x in rows[i, a, s]
        )
    return {**out, **stats}


def replay(root):
    # Only this private capture. Reject substitutions before decoding content.
    manifest = (root / "SHA256SUMS").read_bytes()
    require(sha256(manifest).hexdigest() == PIN)
    files = {}
    for line in manifest.decode().splitlines():
        pin, name = line.split("  ")
        body = (root / name).read_bytes()
        require(sha256(body).hexdigest() == pin)
        files[name] = body
    approved = json.loads(files["prepared.json"])
    rows = defaultdict(list)
    counts = Counter()
    pids = set()
    for phase, n in [("east", 24), ("west", 24), ("returns", 96)]:
        receipt = json.loads(files[phase + "/receipt"])
        pids.add(receipt["pid"])
        require(receipt["ready"] and receipt["attempts"] == n)
    require(len(pids) == 3)
    for i, record in enumerate(approved):

        def receiver(phase, order, i=i):
            it = iter(order)

            def get(wire):
                arm, stage = next(it)
                counts[phase] += 1
                ref = f"{phase}/{counts[phase]:03d}"
                reply = json.loads(files[ref + ".reply"])
                text = reply["text"]
                require(
                    files[ref + ".req"] == wire
                    and reply["wire"] == sha256(wire).hexdigest()
                )
                require(
                    reply["model"] == t.MODEL
                    and reply["finish"] == "stop"
                    and text.strip()
                )
                data = json.loads(json.loads(wire)["messages"][1]["content"])
                if stage != "note":
                    require(solve(data) == t.expected(i, arm, stage))
                rows[i, arm, stage].append(t.parse(i, stage, text))
                return text

            return get

        with TemporaryDirectory() as tmp:
            notes = []
            folder = Path(tmp)
            name = f"pair-{i}.atime"
            for arm in t.ARMS:
                target = folder / arm
                target.mkdir()
                notes.append(
                    t.develop(
                        target, i, arm, receiver(arm, [(arm, s) for s in STAGES[:3]])
                    )
                )
                require(
                    (target / name).read_bytes() == files[f"{arm}-timelines/{name}"]
                )
            require(notes == record["notes"])
            backup = folder / "copy"
            backup.write_bytes(files[f"returns-timelines/{i}.copy"])
            db = t.Timeline.recover(backup, folder / name, expected=record["revision"])
            require(db.path.read_bytes() == files[f"west-timelines/{name}"])
            t.revisit(db, i, notes, record["pins"], receiver("returns", t.visits(i)))
            require(db.path.read_bytes() == files[f"returns-timelines/{name}"])
    require(counts == {"east": 24, "west": 24, "returns": 96})
    return score(rows)


if __name__ == "__main__":
    print(json.dumps(replay(Path(sys.argv[1])), sort_keys=True))

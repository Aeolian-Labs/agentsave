"""Role-aware dated evidence packets for dated event histories.

A derived view over accepted dated events, never authority.  What the model
sees for a claim is the latest *live* row and the role of every other row:

  basis       latest live row for a claim key (independence = distinct dated
              origins behind the live rows; rows repeating one origin count
              once; provenance without an origin is reported as "unknown")
  superseded  an older live row the basis replaced
  withdrawn   the row's origin was retracted by a dated withdrawal notice;
              never cite it as current.  Checked on every claim lookup and for
              every row of the claim, including rows that are only fallbacks
              (a reader that forgets the first withdrawal would revive them)
  withdrawal  the notice row itself: topic "withdraw", value = the origin it
              retracts; it applies to rows at or before the cutoff and stays
              in force for later rows citing that origin
  observation dated row with no competing claim

Claim keys: row["claim"] if present, else row["topic"].  Stream topics
(default: session, memory-snapshot; pass ``stream_topics`` to change them) and
the notice topic are dated observations, not competing values, and stay
"observation".  Independence is a count of distinct origins, not a
probability or a truth vote.
"""

import math
import re

from . import schema

FORMAT = "AgentEvidence/1"
NOTICE_TOPIC = "withdraw"
STREAM_TOPICS = frozenset({"session", "memory-snapshot"})
_UNKNOWN = frozenset({"", "?", "unknown"})

STOP = {
    "what",
    "which",
    "your",
    "have",
    "from",
    "that",
    "this",
    "with",
    "about",
    "when",
    "before",
    "after",
    "did",
    "does",
    "were",
    "was",
    "how",
    "you",
    "the",
    "and",
    "for",
    "most",
    "recent",
    "many",
    "notes",
}
HINTS = {
    "memory": ("memory", "backup", "note", "snapshot", "notes"),
    "session": ("session", "chat", "started", "model", "messages"),
    "identity": ("name", "owner", "persona", "appearance", "policy"),
}


def origin(row):
    """Dated origin behind a row, or "unknown". Rows may carry an explicit origin."""
    value = row.get("origin", row.get("source"))
    if not isinstance(value, str):
        return "unknown"
    value = value.strip()
    return "unknown" if value in _UNKNOWN else value


def _topics(stream_topics):
    return STREAM_TOPICS if stream_topics is None else frozenset(stream_topics)


def claim_key(row, stream_topics=STREAM_TOPICS):
    """Key whose rows are competing values of one claim, else None (observation)."""
    key = row.get("claim", row.get("topic"))
    if not isinstance(key, str) or key in _topics(stream_topics) or key == NOTICE_TOPIC:
        return None
    return key


def _roll_up(events, stream_topics=STREAM_TOPICS):
    """Per-row role/independence for one dated cutoff, and keys left with no live row."""
    stream_topics = _topics(stream_topics)
    notices = {}
    for e in events:
        if e["topic"] == NOTICE_TOPIC:
            prev = notices.get(e["value"])
            if prev is None or e["at"] < prev:
                notices[e["value"]] = e["at"]
    info = []
    live, dead = {}, {}
    for e in events:
        if e["topic"] == NOTICE_TOPIC:
            info.append({"role": "withdrawal", "retracts": e["value"]})
            continue
        o = origin(e)
        key = claim_key(e, stream_topics)
        if o in notices:
            info.append({"role": "withdrawn", "origin": o, "withdrawn_at": notices[o]})
            if key is not None:
                dead.setdefault(key, []).append(len(info) - 1)
            continue
        info.append({"role": "observation", "origin": o})
        if key is not None:
            live.setdefault(key, []).append(len(info) - 1)
    no_basis = sorted(set(dead) - set(live))
    for key, idx in live.items():
        idx.sort(key=lambda i: (events[i]["at"], i))
        touched = len(idx) > 1 or key in dead
        if not touched:
            continue
        base = idx[-1]
        origins = [info[i]["origin"] for i in idx]
        indep = "unknown" if "unknown" in origins else len(set(origins))
        for i in idx[:-1]:
            info[i]["role"] = "superseded"
            info[i]["basis_at"] = events[base]["at"]
        info[base]["role"] = "basis"
        info[base]["independence"] = indep
        info[base]["support_rows"] = len(idx)
    return info, no_basis


def _select(events, question, limit, stream_topics=STREAM_TOPICS):
    """Indices of the rows relevant to the question (dated retrieval scoring)."""
    if not events:
        return []
    stream_topics = _topics(stream_topics)
    q = question.lower()
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", q)
    times = re.findall(r"\b(\d{2}:\d{2})\b", q)
    toks = [t for t in re.findall(r"[a-z0-9]+", q) if len(t) >= 3 and t not in STOP]
    docs = [
        (e["topic"] + " " + str(e["value"]) + " " + e.get("reason", "")).lower()
        for e in events
    ]
    df = {t: sum(1 for d in docs if t in d) for t in toks}
    n = len(events)
    topic = next((k for k, ws in HINTS.items() if any(w in q for w in ws)), None)
    qnums = re.findall(r"\b\d+\b", re.sub(r"\d{4}-\d{2}-\d{2}|\d{2}:\d{2}", " ", q))
    qnums = [x for x in qnums if len(x) >= 2]
    scored = []
    for i, e in enumerate(events):
        d = docs[i]
        s = 0.0
        for day in dates:
            if day in e["at"]:
                s += 2.0
        for tm in times:
            if e["at"][11:16] == tm:
                s += 4.0
        for t in toks:
            if t in d and df.get(t):
                s += math.log(n / df[t])
        if topic and (e["topic"].startswith(topic) or e["topic"] in HINTS[topic]):
            s += 3.0
        if e["topic"] in stream_topics and qnums:
            for num in qnums:
                if f" {num} " in " " + d.replace(",", " "):
                    s += 4.0
        if s > 0:
            scored.append((s, e["at"], i))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [i for _, _, i in sorted(scored[:limit], key=lambda x: x[1])]


def _kept(events, as_of):
    if as_of is None:
        return list(events)
    schema.timestamp(as_of)
    return [e for e in events if e["at"] <= as_of]


def claim(events, key, *, as_of=None, stream_topics=STREAM_TOPICS):
    """One claim lookup: the dated live basis and every role behind it."""
    stream_topics = _topics(stream_topics)
    base = _kept(events, as_of)
    info, no_basis = _roll_up(base, stream_topics)
    rows = [
        dict(
            base[i],
            **{k: v for k, v in info[i].items() if k != "role"},
            role=info[i]["role"],
        )
        for i in range(len(base))
        if claim_key(base[i], stream_topics) == key
    ]
    basis = next((r for r in rows if r["role"] == "basis"), None)
    if basis is None:
        single = [r for r in rows if r["role"] == "observation"]
        basis = single[-1] if single else None
    return {
        "format": FORMAT,
        "topic": key,
        "basis": basis,
        "superseded": [r for r in rows if r["role"] == "superseded"],
        "withdrawn": [r for r in rows if r["role"] == "withdrawn"],
        "no_live_basis": key in no_basis,
    }


def packet(events, question, *, limit=10, as_of=None, stream_topics=STREAM_TOPICS):
    """Structured evidence rows with roles for the rows relevant to ``question``."""
    if not isinstance(question, str):
        raise TypeError("question must be text")
    stream_topics = _topics(stream_topics)
    base = _kept(events, as_of)
    info, no_basis = _roll_up(base, stream_topics)
    rows = []
    for i in _select(base, question, limit, stream_topics):
        e = base[i]
        row = {k: e[k] for k in ("at", "topic", "value", "source", "reason")}
        row.update(info[i])
        rows.append(row)
    return {
        "format": FORMAT,
        "question": question[:200],
        "as_of": as_of if as_of is not None else "latest",
        "rows": rows,
        "no_live_basis": no_basis,
    }


def _tag(row):
    role = row["role"]
    if role == "basis":
        return f"basis; independence={row['independence']}"
    if role == "superseded":
        return f"superseded by {row['basis_at']}"
    if role == "withdrawn":
        return f"withdrawn by {row['withdrawn_at']}; do not cite as current"
    if role == "withdrawal":
        return f"withdrawal: retracts {row['retracts']}"
    return role


def render(pkt):
    """Prompt text: one dated row per line with its role tag."""
    return "\n".join(
        f"[{r['at']}] {r['topic']} [{_tag(r)}]: {r['value']} ({r['reason']})"
        for r in pkt["rows"]
    )


LEGEND = (
    "Role tags: observation = dated row with no competing claim; basis = latest live row for a claim "
    "(independence = distinct dated origins counted once, unknown when provenance has no origin); "
    "superseded = an older live row the basis replaced; withdrawn = retracted by a dated withdrawal "
    "notice, never cite as current; withdrawal = the notice itself."
)

"""Project a pinned checkpoint into one receiver-facing JSON line."""

from dataclasses import dataclass

from . import schema, store

DEFAULT_BUDGET = 4096


@dataclass(frozen=True)
class Packet:
    """Only payload crosses the boundary. Metadata stays with the host."""

    payload: bytes
    checkpoint: str
    budget: int
    rows_read: int
    verified_rows: int
    archive: str

    def deliver(self, receive):
        """Invoke a trusted adapter once. Its return is the digest of bytes read."""
        checksum = store._digest(self.payload)
        if receive(self.payload) != checksum:
            raise ValueError("receiver acknowledgement mismatch")
        return {
            "checkpoint": self.checkpoint,
            "sha256": checksum,
            "bytes": len(self.payload),
            "budget": self.budget,
            "rows_read": self.rows_read,
            "verified_rows": self.verified_rows,
            "archive": self.archive,
        }


def handoff(
    path,
    topic,
    *,
    expected,
    budget=DEFAULT_BUDGET,
    source=None,
    as_of=None,
    with_context=False,
    evidence=False,
):
    """Prepare a topic-specific packet without sending it."""
    schema.digest(expected)
    if type(budget) is not int or not 1 <= budget <= schema.MAX_ROW:
        raise ValueError("invalid packet byte budget (1 to 65536)")
    if type(with_context) is not bool:
        raise ValueError("invalid context option")
    if with_context and (source is not None or as_of is not None or evidence):
        raise ValueError("current context is unavailable for history requests")
    result = store.recall(
        path, topic, expected=expected, source=source, as_of=as_of, evidence=evidence
    )
    request = {"topic": topic}
    if evidence:
        request["evidence"] = True
    if source is not None:
        request["source"] = source
    if as_of is not None:
        request["as_of"] = as_of
    body = {
        "format": "AgentContext/1",
        "request": request,
        "via": result["via"],
        "status": result["status"],
    }
    # Never mix the present summary into a source- or time-filtered answer.
    field = "evidence" if result["via"] == "history" else "value"
    body[field] = result[field]
    verified_rows = 0
    archive = result["archive"]
    if with_context:
        current = store.restore(path, expected=expected)
        body["context"] = {key: current[key] for key in schema.STATE_KEYS}
        verified_rows = current["event_count"]
        archive = current["archive"]
    payload = store._line(body)
    if len(payload) > budget:
        raise ValueError(f"packet exceeds budget; need {len(payload)} bytes")
    return Packet(
        payload, expected, budget, result["rows_read"], verified_rows, archive
    )


def propose(raw, *, expected, topic, at):
    """Turn a receiver's value and reason into a non-persistent review draft."""
    schema.digest(expected)
    if type(raw) is not bytes or len(raw) > schema.MAX_ROW:
        raise ValueError("invalid or oversized receiver reply")
    data = schema.decode(raw)
    schema.fields(data, {"value", "reason"})
    event = dict(data, topic=topic, at=at, source="receiver-proposal")
    schema.event(event)
    draft = store._line(
        {"format": "AgentProposal/1", "parent": expected, "event": event}
    )
    if len(draft) > schema.MAX_ROW:
        raise ValueError("proposal too large")
    return draft


def accept(parent, path, draft, *, expected, approved):
    """Append only the reviewed event, under the externally supplied parent pin."""
    event = _reviewed(draft, expected=expected, approved=approved)
    return store.fork(parent, path, {"events": [event]}, expected=expected)


def _reviewed(draft, *, expected, approved):
    schema.digest(expected)
    schema.digest(approved)
    if type(draft) is not bytes or len(draft) > schema.MAX_ROW:
        raise ValueError("invalid or oversized proposal")
    if store._digest(draft) != approved:
        raise ValueError("proposal differs from approval")
    doc = schema.decode(draft)
    schema.fields(doc, {"format", "parent", "event"})
    if doc["format"] != "AgentProposal/1" or doc["parent"] != expected:
        raise ValueError("wrong proposal format or parent")
    event = doc["event"]
    schema.event(event)
    if event["source"] != "receiver-proposal" or store._line(doc) != draft:
        raise ValueError("invalid proposal source or encoding")
    return event

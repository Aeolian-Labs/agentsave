"""Single-file checkpoints. The first two lines locate and bind the rest."""

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from . import schema

MAGIC = b"AgentSave/1 "


def _line(value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return text.encode("utf-8") + b"\n"


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def save(path, state):
    """Write a new root checkpoint and return its content ID."""
    return _write(path, state, None)


def fork(parent, path, update, *, expected=None):
    """Append events to a verified parent; replace notes or tasks only if supplied."""
    base = restore(parent, expected=expected, full=True)
    return _write(path, _apply(base, update), base["id"])


def _additions(update):
    if not isinstance(update, dict) or update.keys() - {"events", "working", "tasks"}:
        raise ValueError("invalid update fields")
    new = update.get("events", [])
    schema.sequence(new)
    return new


def _apply(base, update):
    new = _additions(update)
    state = {
        "identity": base["identity"],
        "working": update.get("working", base["working"]),
        "tasks": update.get("tasks", base["tasks"]),
        "events": base["events"] + new,
    }
    return state


def _write(path, state, parent):
    checkpoint, chunks = _encode(state, parent)
    _publish(Path(path), chunks)
    return checkpoint


def _encode(state, parent):
    schema.fields(state, schema.STATE_KEYS | {"events"})
    schema.context(state)
    schema.sequence(state["events"])
    index, summary = [], {}
    rows, _ = _extend_index(index, summary, 0, state["events"])
    checkpoint, manifest = _manifest(state, parent, index, summary)
    tag = MAGIC + checkpoint.encode() + b"\n"
    return checkpoint, [tag, manifest, *rows]


def _extend_index(index, summary, total, events):
    """Mutate only a private, verified prefix; discard it on any error."""
    if len(index) + len(events) > schema.MAX_EVENTS:
        raise ValueError("invalid event list or too many events")
    rows = []
    previous = index[-1][0] if index else ""
    for event in events:
        schema.event(event)
        if event["at"] < previous:
            raise ValueError("observations must be in time order")
        previous = event["at"]
        row = _line(event)
        total += len(row)
        if len(row) > schema.MAX_ROW or total > schema.MAX_BODY:
            raise ValueError("event or archive too large")
        rows.append(row)
        topic = event["topic"]
        index.append([event["at"], topic, len(row), _digest(row)])
        summary[topic] = event["value"]
    return rows, total


def _manifest(state, parent, index, summary):
    header = {key: state[key] for key in ("identity", "working", "tasks")}
    manifest = _line(dict(header, parent=parent, summary=summary, index=index))
    if len(manifest) > schema.MAX_HEADER:
        raise ValueError("manifest too large")
    return _digest(MAGIC + manifest), manifest


def _publish(path, chunks):
    # Same directory: link is an atomic create-if-absent, unlike replace().
    fd, name = tempfile.mkstemp(prefix=".agentsave-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.writelines(chunks)
            output.flush()
            os.fsync(output.fileno())
        os.link(name, path)
    finally:
        os.unlink(name)
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _reader(path):
    fd = os.open(path, os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError("expected a regular file")
    return os.fdopen(fd, "rb")


def _open_header(stream, expected):
    tag = stream.readline(len(MAGIC) + 65)
    manifest = stream.readline(schema.MAX_HEADER + 1)
    if len(manifest) > schema.MAX_HEADER:
        raise ValueError("manifest too large")
    checkpoint = _digest(MAGIC + manifest)
    if tag != MAGIC + checkpoint.encode() + b"\n":
        raise ValueError("checkpoint mismatch")
    if expected is not None and expected != checkpoint:
        raise ValueError("not the expected checkpoint")
    header = schema.decode(manifest)
    schema.manifest(header)
    if _line(header) != manifest:
        raise ValueError("noncanonical manifest")
    index = header.pop("index")
    header.update(id=checkpoint, event_count=len(index))
    return header, index


def _read_event(stream, entry):
    at, topic, length, digest = entry
    raw = stream.read(length)
    if len(raw) != length or _digest(raw) != digest:
        raise ValueError("missing or changed evidence")
    event = schema.decode(raw)
    schema.event(event)
    if _line(event) != raw:
        raise ValueError("noncanonical event")
    if (event["at"], event["topic"]) != (at, topic):
        raise ValueError("event does not match index")
    return event


def restore(path, *, full=False, expected=None):
    """Verify the complete archive before returning context."""
    with _reader(path) as stream:
        return _restore_stream(stream, expected, full)


def _restore_stream(stream, expected, full):
    context, index = _open_header(stream, expected)
    events = [_read_event(stream, entry) for entry in index]
    if stream.read(1):
        raise ValueError("unlisted data")
    if {event["topic"]: event["value"] for event in events} != context["summary"]:
        raise ValueError("summary does not match replay")
    if full:
        context["events"] = events
    return dict(context, archive="complete")


def verify(path, *, expected=None):
    """Check every row without returning memory contents."""
    context = restore(path, expected=expected)
    return {key: context[key] for key in ("id", "event_count", "archive")}


def recall(path, topic, *, source=None, as_of=None, expected=None, evidence=False):
    """Look up a latest value, or the latest matching original observation."""
    schema.text(topic)
    if type(evidence) is not bool:
        raise ValueError("invalid evidence option")
    if source is not None:
        schema.text(source)
    if as_of is not None:
        schema.timestamp(as_of)
    with _reader(path) as stream:
        header, index = _open_header(stream, expected)
        found = None
        rows_read = 0
        if source is None and as_of is None and not evidence:
            value = header["summary"].get(topic)
            via = "summary"
        else:
            via = "history"
            offset = stream.tell() + sum(entry[2] for entry in index)
            for entry in reversed(index):
                offset -= entry[2]
                if entry[1] != topic or (as_of is not None and entry[0] > as_of):
                    continue
                stream.seek(offset)
                event = _read_event(stream, entry)
                rows_read += 1
                if source is None or source == event["source"]:
                    found = event
                    break
            value = None if found is None else found["value"]
    return {
        "id": header["id"],
        "topic": topic,
        "via": via,
        "status": "absent" if value is None else "found",
        "value": value,
        "evidence": found,
        "rows_read": rows_read,
        "archive": "not_checked",
    }

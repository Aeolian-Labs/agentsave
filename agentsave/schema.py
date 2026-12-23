"""Shared validation for v1 documents and stored data. Errors omit the input."""

import json
import re
from datetime import datetime

MAX_BODY = 64 * 1024 * 1024
MAX_ROW = 64 * 1024
MAX_HEADER = 8 * 1024 * 1024
MAX_EVENTS = 32768
STATE_KEYS = {"identity", "working", "tasks"}


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def decode(raw):
    if len(raw) > MAX_BODY:
        raise ValueError("input too large")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("invalid or ambiguous UTF-8 JSON") from None


def text(value, *, blank=False):
    if not isinstance(value, str) or (not blank and not value.strip()):
        raise ValueError("invalid text field")
    try:
        if len(value.encode("utf-8")) > MAX_ROW:
            raise ValueError("text field too large")
    except UnicodeError:
        raise ValueError("invalid Unicode") from None


def timestamp(at):
    if not isinstance(at, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", at
    ):
        raise ValueError("expected UTC YYYY-MM-DDTHH:MM:SSZ")
    try:
        datetime.fromisoformat(at)
    except ValueError:
        raise ValueError("invalid UTC date or time") from None


def fields(obj, keys):
    if not isinstance(obj, dict) or obj.keys() != keys:
        raise ValueError("missing or unexpected fields")


def sequence(value):
    if type(value) is not list:
        raise ValueError("expected a JSON array")


def context(obj):
    text(obj["identity"])
    text(obj["working"], blank=True)
    sequence(obj["tasks"])
    for task in obj["tasks"]:
        text(task)


def event(item):
    fields(item, {"at", "topic", "source", "value", "reason"})
    timestamp(item["at"])
    for key in ("topic", "source", "value", "reason"):
        text(item[key])


def digest(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("invalid digest")


def manifest(obj):
    fields(obj, STATE_KEYS | {"index", "parent", "summary"})
    context(obj)
    if obj["parent"] is not None:
        digest(obj["parent"])
    index = obj["index"]
    if not isinstance(index, list) or len(index) > MAX_EVENTS:
        raise ValueError("invalid index")
    topics = set()
    total = 0
    previous = ""
    for entry in index:
        if not isinstance(entry, list) or len(entry) != 4:
            raise ValueError("invalid index entry")
        at, topic, length, fingerprint = entry
        timestamp(at)
        text(topic)
        digest(fingerprint)
        if at < previous or type(length) is not int or not 1 <= length <= MAX_ROW:
            raise ValueError("invalid index order or length")
        previous = at
        topics.add(topic)
        total += length
    if total > MAX_BODY:
        raise ValueError("archive too large")
    fields(obj["summary"], topics)
    for value in obj["summary"].values():
        text(value)

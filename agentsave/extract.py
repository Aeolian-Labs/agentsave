"""Shared local-model JSON extraction.

Local models rarely return bare JSON: replies are often fenced or wrapped in
prose.  One extractor serves panel runners and any tool parsing, and every
score that parses a reply should name the mode it used.

Modes:
  strict  the whole reply is one JSON object
  fence   no prose around the object: the whole reply is one fenced block
          around a JSON object, or bare JSON as in strict (the sealed
          reason-01 "fence" column is this union, which is why it also
          counts the 14 bare replies)
  first   first fenced block that parses to an object, else the first JSON
          object found anywhere in the text

A reply that parses to a list, number or string is not an object: return None.
"""

import json
import re

MODES = ("strict", "fence", "first")

_FENCE_FULL = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.DOTALL)
_FENCE_ANY = re.compile(r"```(?:json)?\s*\n(.*?)```", re.DOTALL)
_DECODER = json.JSONDecoder()


def _object(text):
    try:
        obj = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def unwrap(text):
    """Inner text when the whole reply is exactly one fenced block, else None."""
    if not isinstance(text, str):
        return None
    m = _FENCE_FULL.fullmatch(text.strip())
    return m.group(1) if m else None


def first(text):
    """First fenced object, else first JSON object anywhere, else None."""
    if not isinstance(text, str):
        return None
    for m in _FENCE_ANY.finditer(text):
        obj = _object(m.group(1))
        if obj is not None:
            return obj
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = _DECODER.raw_decode(text, i)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def parse(text, mode="first"):
    """Return the reply's JSON object under ``mode``, or None."""
    if mode not in MODES:
        raise ValueError("unknown parse mode")
    if not isinstance(text, str):
        return None
    if mode == "strict":
        return _object(text)
    if mode == "fence":
        inner = unwrap(text)
        return _object(inner if inner is not None else text)
    return first(text)


def parse_report(text):
    """Try strictest-first; return (object, mode) so a score can state the parse used."""
    for mode in MODES:
        obj = parse(text, mode)
        if obj is not None:
            return obj, mode
    return None, None


def extract_json(text):
    """Panel-runner alias for the ``first`` mode."""
    return parse(text, "first")

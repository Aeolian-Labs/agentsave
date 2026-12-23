"""Synthetic cold family lookup vs full materialization. No latency claims."""

import hashlib
import json
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, lineage, pages, schema, segments, store

FAMILIES = ((1, 2, 3), (4, 56, 112), (5, 16, 32, 48, 64, 80, 96, 111))


def fixture(mixed):
    rows = []
    for k in range(1, 113):
        family = next((f for f in FAMILIES if k in f), (k,))
        i = family.index(k)
        rows.append(
            {
                "at": "2042-03-03T12:00:00Z",
                "topic": "route",
                "value": "DL"[i % 2],
                "source": f"correction:{family[i - 1]}" if i else f"field:{k}",
                "reason": hashlib.shake_256(str(k).encode()).hexdigest(256)
                if mixed
                else "x" * 512,
            }
        )
    return rows


@contextmanager
def costs():
    # This fixture has only successful publications, unique rows and no retries.
    stats = {
        "opens": 0,
        "bytes": 0,
        "inflated": 0,
        "encodes": 0,
        "event_checks": 0,
        "published": 0,
    }
    reader, inflate, encode, check = (
        store._reader,
        pages._inflate,
        store._encode,
        schema.event,
    )
    publish, advance = store._publish, segments._advance

    def counted(path):
        stream = reader(path)
        stats["opens"] += 1
        stats["bytes"] += Path(path).stat().st_size
        return stream

    def decoded(*args):
        data = inflate(*args)
        stats["inflated"] += len(data)
        return data

    def checkpoint(*args):
        stats["encodes"] += 1
        return encode(*args)

    def validated(item):
        stats["event_checks"] += 1
        return check(item)

    def writer(fn):
        def wrapped(path, *args):
            fn(path, *args)
            stats["published"] += path.stat().st_size

        return wrapped

    with (
        patch.object(store, "_reader", counted),
        patch.object(pages, "_inflate", decoded),
        patch.object(store, "_encode", checkpoint),
        patch.object(schema, "event", validated),
        patch.object(store, "_publish", writer(publish)),
        patch.object(segments, "_advance", writer(advance)),
    ):
        yield stats


def space(paths):
    sizes = [p.stat() for p in paths]
    return {
        "files": len(sizes),
        "payload": sum(s.st_size for s in sizes),
        "allocated": sum(s.st_blocks * 512 for s in sizes),
    }


def forward(events, row):
    families = {}
    for n, event in enumerate(events, 1):
        src = event["source"]
        family = (
            families[int(src.split(":")[1])] if src.startswith("correction:") else []
        )
        family.append({"row": n, "event": event})
        families[n] = family
    return families[row]


def sample(mixed):
    events = fixture(mixed)
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        root, index = d / "site.aseg", d / "site.alink"
        with costs() as create:
            tip = Segments.create(
                root, {"identity": "lab", "working": "", "tasks": [], "events": []}
            )
        with costs() as append:
            for item in events:
                tip = tip.record({"events": [item]})
        rev = tip.revision
        loose = space(root.iterdir())
        with costs() as unpacked:
            before = Segments.open(root, "main", expected=rev)
        with costs() as pack:
            pages.pack(root, "main", expected=rev)
        with costs() as packed:
            view = pages.open_packed(root, "main", expected=rev)
        with costs() as build:
            pin = lineage.build(root, "main", index, expected=rev)
        with costs() as warm:
            history = forward(view.restore()["events"], 56)
        warm["scanned"] = len(events)
        if history != forward(events, 56) or before.restore() != view.restore():
            raise AssertionError("wrong snapshot")
        before.export(d / "original")
        view.export(d / "copy")
        if (d / "original").read_bytes() != (d / "copy").read_bytes():
            raise AssertionError("wrong export")
        queries = []
        for row in range(1, len(events) + 1):
            with costs() as work:
                answer = lineage.trace(
                    root, "main", index, row=row, expected=rev, index_pin=pin
                )
            family = forward(events, row)
            if answer != {
                "archive": "not_checked",
                "branch": "main",
                "revision": rev,
                "origin": family[0]["row"],
                "latest": family[-1]["row"],
                "history": family,
            }:
                raise AssertionError("wrong history")
            queries.append(
                {
                    **work,
                    "row": row,
                    "rows": [e["row"] for e in family],
                    "sha256": hashlib.sha256(store._line(answer)).hexdigest(),
                }
            )
        return {
            "revision": rev,
            "index_pin": pin,
            "create": create,
            "append": append,
            "loose": loose,
            "pack": pack,
            "pages": space(root.glob("*.apage")),
            "index": space([index]),
            "unpacked": unpacked,
            "packed": packed,
            "build": build,
            "warm": warm,
            "queries": queries,
        }


if __name__ == "__main__":
    print(json.dumps({"repeat": sample(False), "mixed": sample(True)}, sort_keys=True))

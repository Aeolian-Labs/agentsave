"""Logical file bytes and encoding work, not disk traffic or elapsed speed."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, Timeline, store

from .twins import stamp


def measure(count):
    with tempfile.TemporaryDirectory() as folder:
        d = Path(folder)
        root = d / "lab.aseg"
        path = d / "lab.atime"
        state = {"identity": "Inspector", "working": "", "tasks": [], "events": []}
        journal = Timeline.create(path, state)
        segments = Segments.create(root, state)

        def inventory():
            return {p: p.stat().st_size for p in root.iterdir()}

        previous = inventory()
        jbytes = sbytes = jlast = slast = 0
        if not 1 <= count <= 127:
            raise ValueError("use 1 to 127 updates")
        for n in range(count):
            delta = {
                "events": [
                    {
                        "at": stamp(1),
                        "topic": "trial",
                        "source": str(n),
                        "reason": "x" * 512,
                        "value": str(n),
                    }
                ]
            }
            journal = journal.record(delta)
            segments = segments.record(delta)
            if journal.status()["id"] != segments.checkpoint:
                raise AssertionError("checkpoint mismatch")
            current = inventory()
            jlast = path.stat().st_size
            slast = sum(
                size
                for p, size in current.items()
                if p not in previous or p.suffix == ".head"
            )
            jbytes += jlast
            sbytes += slast
            previous = current
        journal.export(d / "a")
        segments.export(d / "b")
        if (d / "a").read_bytes() != (d / "b").read_bytes():
            raise AssertionError("export mismatch")

        def metrics(load, written, last):
            with (
                patch.object(store, "_reader", wraps=store._reader) as reader,
                patch.object(store, "_encode", wraps=store._encode) as encode,
            ):
                if load() != segments.restore():
                    raise AssertionError("cold mismatch")
                return {
                    "written": written,
                    "last": last,
                    "cold_encodes": encode.call_count,
                    "cold_files": reader.call_count,
                    "cold_bytes": sum(
                        Path(call.args[0]).stat().st_size
                        for call in reader.call_args_list
                    ),
                }

        return {
            "journal": metrics(
                lambda: Timeline.open(path, expected=journal.revision).restore(
                    full=True
                ),
                jbytes,
                jlast,
            ),
            "segments": metrics(
                lambda: Segments.open(
                    root, "main", expected=segments.revision
                ).restore(),
                sbytes,
                slast,
            ),
        }


if __name__ == "__main__":
    print(json.dumps({n: measure(n) for n in (8, 32, 112)}, sort_keys=True))

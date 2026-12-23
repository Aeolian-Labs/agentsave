"""Storage and cold validation work for immutable page copies, excluding directory metadata."""

import hashlib
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from agentsave import Segments, pages, store

from .twins import stamp


def measure(n, *, mixed=False):
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        root = d / "test.aseg"
        head = Segments.create(
            root, {"identity": "Inspector", "working": "", "tasks": [], "events": []}
        )
        for i in range(n):
            reason = (
                hashlib.shake_256(str(i).encode()).hexdigest(256)
                if mixed
                else "x" * 512
            )
            head = head.record(
                {
                    "events": [
                        {
                            "at": stamp(1),
                            "topic": "trial",
                            "source": str(i),
                            "reason": reason,
                            "value": str(i),
                        }
                    ]
                }
            )

        def read(load):
            with (
                patch.object(store, "_reader", wraps=store._reader) as r,
                patch.object(store, "_encode", wraps=store._encode) as e,
            ):
                got = load(root, "main", expected=head.revision)
                if got.restore() != head.restore():
                    raise AssertionError("wrong state")
                return {
                    "opens": r.call_count,
                    "encodes": e.call_count,
                    "bytes": sum(
                        Path(call.args[0]).stat().st_size for call in r.call_args_list
                    ),
                }

        def space(files):
            stats = [p.stat() for p in files]
            return {
                "files": len(stats),
                "payload": sum(s.st_size for s in stats),
                "allocated": sum(s.st_blocks * 512 for s in stats),
            }

        before = read(Segments.open)
        loose = space(root.iterdir())
        with patch.object(store, "_reader", wraps=store._reader) as reader:
            pages.pack(root, "main", expected=head.revision)
        extra = space(root.glob("*.apage"))
        after = read(pages.open_packed)
        head.export(d / "control")
        pages.open_packed(root, "main", expected=head.revision).export(d / "test")
        if (d / "test").read_bytes() != (d / "control").read_bytes():
            raise AssertionError("wrong archive")
        return {
            "before": before,
            "after": after,
            "loose": loose,
            "extra": extra,
            "build_opens": reader.call_count,
        }


if __name__ == "__main__":
    print(
        json.dumps(
            {"repeat": measure(112), "mixed_hex": measure(112, mixed=True)},
            sort_keys=True,
        )
    )

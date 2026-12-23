"""Count checkpoint encodes and journal bytes, not filesystem traffic or time."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agentsave import Timeline, store, timeline


def measure(depths=(1, 16, 64, 112)):
    records = []
    for depth in depths:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "probe.atime"
            t = Timeline.create(
                path,
                {
                    "identity": "Inspector",
                    "working": "Review",
                    "tasks": [],
                    "events": [],
                },
            )
            update = {
                "events": [
                    {
                        "at": "2041-01-01T00:00:00Z",
                        "topic": "inspection",
                        "source": "trial",
                        "reason": "repeat",
                        "value": "PASS",
                    }
                ]
            }
            for _ in range(depth - 1):
                t = t.record(update)
            before = path.stat().st_size
            with (
                patch.object(store, "_encode", wraps=store._encode) as encode,
                patch.object(timeline, "_replace", wraps=timeline._replace) as replace,
            ):
                advanced = t.record(update)
                single = encode.call_count
                published = len(replace.call_args.args[2])
                encode.reset_mock()
                Timeline.open(path, expected=advanced.revision)
                cold = encode.call_count
            records.append(
                {
                    "depth": depth,
                    "before": before,
                    "published": published,
                    "growth": published - before,
                    "new_encodes": single,
                    "open_encodes": cold,
                }
            )
    return records


def burst(n=64):
    """Same ordinary checkpoint sequence, with one or many publication boundaries."""
    with TemporaryDirectory() as directory:
        root = Path(directory)
        start = {
            "identity": "Inspector",
            "working": "Review",
            "tasks": [],
            "events": [],
        }
        updates = [{"working": f"Step {j:03d}"} for j in range(n)]
        separate = Timeline.create(root / "separate.atime", start)
        grouped = Timeline.create(root / "batch.atime", start)
        with patch.object(timeline, "_replace", wraps=timeline._replace) as write:
            for update in updates:
                separate = separate.record(update)
            sizes = [len(call.args[2]) for call in write.call_args_list]
            write.reset_mock()
            grouped = grouped.record_many(updates)
            group_sizes = [len(call.args[2]) for call in write.call_args_list]
        if (
            separate.path.read_bytes() != grouped.path.read_bytes()
            or separate.log()
            != Timeline.open(grouped.path, expected=separate.revision).log()
        ):
            raise ValueError("different journals")
        return {
            "singles": len(sizes),
            "batch": len(group_sizes),
            "separate_bytes": sum(sizes),
            "batch_bytes": sum(group_sizes),
        }


if __name__ == "__main__":
    print(json.dumps({"burst": burst(), "depths": measure()}, sort_keys=True))

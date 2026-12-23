"""Standalone demo reader. Only consumes packets from the trusted host adapter."""

import hashlib
import json
import sys


def main():
    limit = 65536
    raw = sys.stdin.buffer.read(limit + 1)
    if not raw or len(raw) > limit:
        raise SystemExit(2)
    packet = json.loads(raw.decode("utf-8"))
    if packet["status"] == "absent":
        answer = None
    elif packet["via"] == "history":
        answer = packet["evidence"]["value"]
    else:
        answer = packet["value"]
    print(
        json.dumps(
            {
                "answer": answer,
                "received": raw.decode("utf-8"),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    )


if __name__ == "__main__":
    main()

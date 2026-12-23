"""Post hoc sensitivity only. Never change the original score or any reply."""

import json
import re
import sys
from pathlib import Path

from . import continuity as c


def unwrap(text):
    match = re.fullmatch(r"```(?:json)?\s*\n([^`]+)\n```", text.strip())
    return match[1] if match else text


def diagnostic(folder):
    c.replay(folder)
    items = list(c.trials())
    answers = []
    count = 0
    for n, (*_, raw) in enumerate(items, 1):
        if (folder / f"{n:03d}.req").read_bytes() != raw:
            raise ValueError("request drift")
        a = c.schema.decode((folder / f"{n:03d}.reply").read_bytes())["text"]
        unwrapped = unwrap(a)
        count += unwrapped != a
        answers.append(unwrapped)
    print(
        json.dumps(
            {"post_hoc_only": c.score(items, answers), "unwrapped": count},
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    diagnostic(Path(sys.argv[1]))

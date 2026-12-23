# How did the observation change?

Two histories can end at D for different reasons. Given one known row number,
`agentsave.lineage.trace` returns the original observation and **all** of its
explicit corrections in row order. It can answer from just the relevant packed
pages. It does not decide whether the latest report is true.

## Try it

Run the following with `/usr/bin/python3 -BS` from the project root. Synthetic
example; keep real archives and their trust references in separate custody.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from agentsave import Segments, lineage, pages


def report(day, value, source, reason):
    return {
        "at": f"2042-03-{day:02d}T08:00:00Z",
        "topic": "route",
        "value": value,
        "source": source,
        "reason": reason,
    }


with TemporaryDirectory() as tmp:
    root, index = Path(tmp) / "lab.aseg", Path(tmp) / "march.alink"
    first = report(1, "D", "scout", "bridge open")
    tip = Segments.create(
        root,
        {
            "identity": "guide",
            "working": "",
            "tasks": [],
            "events": [first, first.copy()],
        },
    )
    tip = tip.record({"events": [report(2, "L", "correction:1", "closure reported")]})
    tip = tip.record({"events": [report(3, "D", "correction:3", "wrong bridge")]})
    rev = tip.revision
    pages.pack(root, "main", expected=rev)
    pin = lineage.build(root, "main", index, expected=rev)
    # Keep rev and pin independently. At lookup, use those original references.
    for row in (3, 2):
        result = lineage.trace(
            root, "main", index, row=row, expected=rev, index_pin=pin
        )
        print([(r["row"], r["event"]["value"]) for r in result["history"]])
        print(result["archive"])
```

```text
[(1, 'D'), (3, 'L'), (4, 'D')]
not_checked
[(2, 'D')]
not_checked
```

Row 2 has the exact same original bytes as row 1. Only row 1 was corrected.
Asking from row 3 returns rows 1, 3 and 4, including dates, sources and reasons.
`origin` and `latest` refer to this family, not to the whole topic. Two later
edits citing the same earlier row both belong. A new reading with no explicit
link starts another family. Equal timestamps preserve insertion order. This is
a host query, not a context packet, a topic search or a model judgment.

## What has to survive

* `build` runs the full [packed validation](GUARDED.md) under the store lock,
  checks every `correction:N` against an earlier row on the same topic and writes
  a new private file outside the store. Use a fresh destination. Keep the returned
  SHA-256 and the accepted revision independently of the data being checked.
  Never adopt a digest calculated from an offered index. A pin verifies bytes;
  it cannot establish authority, truth, or which branch is newest.
* `AgentLinks/1` is one canonical JSON line, at most 2 MiB. It binds branch name,
  revision, ordered correction pairs and the actual pages, newest first. Each
  block lists its last revision, decompressed length, SHA-256 of those inflated
  bytes and row counts per node in physical order. The directory contains no
  observation text, but its links still reveal structure. Keep it private.
* `trace` checks the head at read time and the pinned directory. It reads the
  whole directory, resolves the family and inflates and hashes each required
  page once. It scans lines within those pages but decodes only the selected
  events. Unrelated damage on a **required** page can still prevent the answer.
  A missing unrelated page can spare this lookup while full restoration and
  re-indexing fail. No loose-file fallback. `archive` is always `not_checked`:
  use `pages.open_packed` for full verification. No ongoing lease on the head.
* New heads need new indexes. The directory can be rebuilt from intact pages,
  not used as a backup. Direct page reads do not enforce [recovery grants](GUARDED.md)
  or [requester holds](REQUESTER.md). Keep the ordinary trusted-directory and
  cooperative-writer assumptions. Never use this path to admit a repaired file.

## What it costs

Run `/usr/bin/python3 -BS -m experiments.lineage_cost` on Linux. The fixture has
an empty root, 112 single-observation updates at one timestamp, and repeated or
mixed 512-byte reasons. It differs from the [original page fixture](../experiments/ADAPTIVE.md).
Every row is queried and compared to a forward scan of the input, including
all five fields. These are repeated queries on two synthetic histories.

| Operation | File reads | Repeated bytes | Mixed bytes | Inflated bytes |
|---|---:|---:|---:|---:|
| Full loose read or initial pack input | 226 | 98,533 | 98,533 | 0 |
| Full packed read or index build input | 9 | 14,951 | 45,401 | 98,466 |
| D → L → D at 1, 2, 3 | 3 | 3,724 | 7,797 | 13,343 |
| D → L → D at 4, 56, 112 | 5 | 6,112 | 14,811 | 28,266 |
| Eight edits/readings on seven pages | 9 | 16,257 | 46,427 | 97,584 |

Reads include the head and, for queries, the directory. Each full read performs
one checkpoint encoding and 224 event checks (112 rows checked twice). The
three-row queries perform three event checks and no checkpoint encoding.
An already verified in-memory view needs no file reads to copy and scan all
112 rows. Numbers count opened file sizes, not elapsed time or physical I/O.

Creating the empty root published 254 bytes. The 112 appends still read
5,481,902 bytes across 12,656 opens, encoded 224 checkpoints and published
105,783 bytes including replaced heads. Loose files retained 98,533 bytes
(925,696 allocated here). The first pack added eight files, 14,884 or 45,334
bytes (32,768 or 61,440 allocated). Building the index took another full packed
read and added 1,601 bytes (4,096 allocated). Allocation counts file blocks
only. Compression and allocation can vary. No pruning or automatic packing.

Build only for repeated, localized lookups. Starting with packed pages, the
first query including index creation reads more than one full packed open.
For either three-row example above, building once and querying twice at the
same revision reads fewer bytes than two cold full opens. For example, with
mixed reasons and rows 1, 2, 3 the totals are 60,995 versus 90,802 bytes.
That comparison counts input only, not the index write or CPU time.

The family spread across seven pages costs more bytes per query even after
building. A family spanning every page needs them all plus the index. Keep the
full snapshot for repeated broad queries when memory allows. No larger archive
limit is implied.

Measured Python 3.14 run: `experiments/lineage_cost.py` SHA-256
`290d200f33bc86af5247da413c777c531e7458de9d181390ff905f18c89e8867`;
JSON stdout including LF SHA-256
`658d1b8fad3e8049b6574863f638030dfebe3e2c98c4d665ab44dbf58ff39f88`.

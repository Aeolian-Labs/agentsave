# Writing a group of observations

Use `Segments.record_many` for a set of updates that can become visible together,
such as importing an already collected field log. It creates the same linked
revisions, checkpoint IDs and observations as calling `record` in order. The
branch pointer advances **once**, to the final revision. If the next action
requires a separately published observation, keep using `record` for that step.

## Try a change of mind

Run this Python example from the project root. The return to D is a second
correction, not a replacement for the original report.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from agentsave import Segments, restore

report = {
    "at": "2042-03-03T12:00:00Z",
    "topic": "route",
    "value": "D",
    "source": "dock",
    "reason": "bridge clear",
}
updates = [
    {"events": [dict(report, source="correction:1", value="L", reason="flood")]},
    {"working": "wait for inspection"},
    {"events": [dict(report, source="correction:2", reason="reopened")]},
]
with TemporaryDirectory() as tmp:
    root = Path(tmp) / "log.aseg"
    start = Segments.create(
        root, {"identity": "guide", "working": "", "tasks": [], "events": [report]}
    )
    held = start.revision  # Retain outside the store in actual use.
    end = start.record_many(updates, expected=held)
    current = Segments.open(root, "main", expected=end.revision)
    dst = Path(tmp) / "history.asav"
    current.export(dst)
    history = restore(dst, full=True, expected=end.checkpoint)
    assert history == end.restore()
    print([(event["value"], event["reason"]) for event in history["events"]])
```

```text
[('D', 'bridge clear'), ('L', 'flood'), ('D', 'reopened')]
```

## What the writer verifies

- Supply a nonempty list of the same updates as `record` and a trusted branch
  revision, not a checkpoint ID. Check the branch name separately: two branches
  can share one revision. Keep the new revision independently after success.
- Under the existing directory lock, compare the held revision, handle and live
  branch pointer. Read and verify the entire loose branch, even with a warm handle.
  A packed copy cannot silently replace a missing row. Decode the manifest just
  produced by verification and extend its index and summary in memory. Validate
  additions in order, including time ties, limits and any intermediate state that
  will later change. Emit a full canonical manifest per update for compatible IDs.
- Prepare the whole group before writing any rows. Stage immutable rows and nodes,
  compare pre-existing blobs byte for byte, then reread the complete proposed
  branch with the normal loose verifier **before** replacing the head. This checks
  the links, evidence and final checkpoint, not every historical checkpoint anew.
  Drop the temporary index. No new persistent file type, permission or trusted
  cache. As with `record`, semantic correction-link checks belong to [recovery](RECOVERY.md)
  and [lineage](LINEAGE.md), not event ingestion.
- Intermediate nodes are kept, but no intermediate head, handle or external
  acceptance is issued. Failure before replacement can leave unused blobs and the
  old head. A late error can leave the final head visible even if no pin came back.
  Preserve the intended updates and old pin; compare the observed result with an
  independently verified reconstruction before deciding whether to retry. Never
  infer acceptance just from an offered head. Use trusted stable private directories,
  cooperative writers and ordinary non-mutating JSON inputs. No power-loss guarantee.
- The lock covers the entire group. A larger group delays visibility and stores
  more unpublished data in memory. An interruption can lose all buffered updates
  without another source. The 128-node limit includes the root, each update even
  if empty still takes a node, and all [format limits](FORMAT.md) still apply.
  Rebuild optional packed pages and the separately pinned lookup directory for
  the new revision when needed. They are not kept current on write.

## Measured trade-off

```sh
/usr/bin/python3 -BS -m unittest discover -s tests -p 'test_append*.py' -v
/usr/bin/python3 -BS -m experiments.append_cost
```

Both synthetic histories from [the lookup study](LINEAGE.md) start empty and add
112 single observations, with repeated or mixed reason text. All write counters
below agreed across both inputs. Each row covers **all updates**, excluding root
creation (254 bytes published), optional handle acquisition and subsequent reads.
The grouped figures include both full checks. `rebuild` is an experiment-only
control using the full encoder at every intermediate step instead of extending the
index. All six paths produced identical loose files and exports within each input.

| Writer | Group | Head changes | Opens | Input B | Event checks | Full encodes | Manifests | Manifest B | Published B | Syncs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| record | 1 | 112 | 12656 | 5481902 | 18760 | 224 | 224 | 1338776 | 105783 | 672 |
| indexed | 1 | 112 | 25424 | 11054579 | 25200 | 224 | 336 | 2014024 | 105783 | 672 |
| indexed | 4 | 28 | 6356 | 2763675 | 6384 | 56 | 168 | 1009888 | 100155 | 504 |
| indexed | 16 | 7 | 1589 | 690944 | 1680 | 14 | 126 | 758854 | 98748 | 462 |
| indexed | 112 | 1 | 227 | 98720 | 336 | 2 | 114 | 687130 | 98346 | 450 |
| rebuild | 16 | 7 | 1589 | 690944 | 7896 | 126 | 126 | 758854 | 98748 | 462 |

**Grouping** reduced reads. The individual writer opened 112 heads, 6,328 nodes
and 6,216 rows. Groups of 16 opened 7 heads, 798 nodes and 784 rows, reducing
input bytes by 87.4%. **Extending the index** saved 78.7% of the event checks
against the same grouping with full re-encoding. It saved no further file reads
or manifest bytes. Even one large group still serializes the growing manifest
at every step. For these fixed-size events, that cumulative work remains quadratic.

The one-item group lost to `record` because of the extra readback. The last group
of 16 alone used 419 opens and 182,946 input bytes; the last individual write
used 224 opens and 97,651 bytes for just one update. Including a fresh full open
before every call gives 2,275 opens and 987,511 bytes for groups of 16 versus
25,312 opens and 10,963,804 bytes for singles. These are separate handle costs
added to the measured calls, not simulated process restart times.

Final loose storage stayed at 226 files, 98,533 bytes payload and 925,696 bytes
allocated here. A fresh full loose open read all 226; a retained snapshot's
`restore()` opened none and did not recheck disk. Packing still required a full
loose read. On mixed text a packed open read 9 files and 45,401 bytes; building
the lookup directory required another such read and published 1,601 bytes.

Opens count successful application data-file readers, not temporary files,
directories or metadata operations. These fixtures read complete files and have
unique rows, no conflicts and no retries. Checks count event validator calls;
full encodes count complete state encodings; manifests count all complete header
serializations, including the incremental path. Published bytes include replaced
heads; syncs count file and directory `fsync` calls. Allocation uses reported
file blocks, excluding directory overhead. These are local work counts, not
latency, physical I/O or a general recommendation for batch size.

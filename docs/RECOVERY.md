# Development-preserving recovery

Use `Segments` when one named branch needs many separately published updates.
It is an opt-in Python API alongside [Timeline](TIMELINE.md), not a new default.
Each `.aseg` directory holds immutable event rows and linked delta nodes shared by
its branches. Only a small named head is replaced on an advance. A pinned open
checks one branch back to its root, reads all its rows and encodes the selected
checkpoint once. It does not replay or verify every historical checkpoint or
check unrelated branches. Keep the `.atime` engine for its cursor, named slots,
batch updates, merge, explorer and whole-graph backups.

## Try a repair

Run this Python example from the repository root in a fresh process. It deliberately
removes a row **only in a disposable directory**. The safety rule is simple: the
older backup may supply an exact observation, never decide what is current.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from agentsave import Segments, Timeline, recall, restore
from agentsave.recovery import authorize, repair

with TemporaryDirectory() as tmp:
    d = Path(tmp)
    root, old, policy = d / "lab.aseg", d / "then.asav", d / "accepted.authority"
    day5 = {
        "at": "2041-01-05T09:00:00Z",
        "topic": "route",
        "source": "scout",
        "value": "bridge",
        "reason": "open",
    }
    day8 = {
        "at": "2041-01-08T09:00:00Z",
        "topic": "route",
        "source": "correction:1",
        "value": "ferry",
        "reason": "bridge report withdrawn",
    }
    start = Segments.create(
        root, {"identity": "guide", "working": "map", "tasks": [], "events": [day5]}
    )
    start.export(old)
    (original_row,) = root.glob("*.row")
    present = start.record({"events": [day8], "working": "check tide"})
    # A trusted host approves the current revision and this particular older file.
    accepted = authorize(
        root, "main", policy, expected=present.revision, sources={old: start.revision}
    )
    original_row.unlink()
    out = d / "repaired.asav"
    receipt = repair(policy, old, out, expected=accepted)
    assert receipt["rows"] == [1] and receipt["corrections"] == [[1, 2]]
    assert restore(out, full=True, expected=present.checkpoint) == present.restore()
    assert recall(out, "route", as_of=day5["at"])["value"] == "bridge"
    assert recall(out, "route")["value"] == "ferry"
    # Resume in a new independent journal; the damaged store is still untouched.
    resumed = Timeline.import_save(d / "next.atime", out, expected=present.checkpoint)
    assert resumed.restore(full=True) == present.restore()
    print(receipt["rows"], resumed.restore()["working"])
```

## Acceptance and failure boundaries

- The **revision** identifies a node, including its predecessor, delta and checkpoint.
  The **checkpoint** identifies an ordinary [AgentSave/1](FORMAT.md) export including its
  parent ID. A held handle is an in-memory snapshot. `earlier.branch("other")` shares
  history without moving `main`. `Segments.open(root, "main", expected=revision)`
  checks the branch pointer. Without `expected`, opening is inspection only.
- **Authority** is a host decision. While intact, review the branch, corrections and
  sources, write a new policy outside the store, then retain the returned digest as
  the latest acceptance for that branch in independently protected storage. Preserve
  the previous acceptance until the new one is durable. This is not atomic with an
  edit. Do not take that digest from recovery media. An old digest explicitly selects
  an old acceptance. No automatic promotion or freshness oracle exists. If the host
  can lose or roll back the digest too, a synchronized replacement still works.
  With no trusted acceptance, inspect copies without treating them as current.
- `authorize` binds the branch, root path, accepted revision, checkpoint, correction
  links and 1–16 approved ancestor/current exports. Use `correction:N` as an event
  source to reference an earlier one-based row on the same topic. It records the
  relationship without deleting evidence. The usual last-value summary still applies;
  AgentSave does not judge whether a correction is justified. A host must review it.
- Sources must be separate, single-link regular files outside the working store.
  Both the absolute path and the opened file's device, inode, change time, size and
  verified checkpoint must match. A different path with equal bytes is not approved.
  Renaming, copying, metadata changes or remounting can require renewed enrollment
  **while the trusted state is available**. This binds local backup objects, not
  authorship, physical acquisition history or an independent device. An identical
  shared ancestor has one content identity; the host chooses which copy to trust.
- `repair` requires the accepted live head and intact linked metadata. It substitutes
  only missing or digest-damaged event data from matching positions of one fully
  verified donor. It refuses absent donor rows, wrong versions, broken metadata,
  intact no-ops and incomplete repairs. `recover(policy, source, out, expected=accepted)`
  in `agentsave.recovery` instead requires a whole export enrolled **at** acceptance
  (`sources={old: start.revision, current: present.revision}` after exporting both).
  It works without the store, so it cannot detect a later acceptance unknown to its
  caller. Both check the full rebuilt checkpoint before publishing a fresh `.asav`,
  verify it again and never move a branch. Neither reconstructs an entire graph.
- Linux, trusted stable private directories without symlinks, cooperative writers,
  synthetic data, ordinary JSON inputs, no concurrent input mutation. Use separate
  failure domains for scope-appropriate redundant copies and the host's acceptance
  record. All files are plaintext. No protection against a hostile host, false
  observations, arbitrary filesystem races or loss of every trusted reference.
  `flock` on the store directory serializes edits. Sync immutable files before
  publishing the head. Failed operations can leave an incomplete new directory,
  unused blobs or a visible complete result after a late error. Inspect before
  retrying. No garbage collection or power-loss qualification. Never delete a
  shared row in a real store: every descendant may need it.
- Up to 128 linked nodes per path, 16 MiB aggregate node metadata per path and
  existing `.asav` row, event and size limits. No total store quota. `record()`
  revalidates its base and constructs the full next checkpoint in memory. Cold reads
  and write validation still scale with history. Small files also cost directory
  entries, syncs and block space. See [measurements](../experiments/RECOVERY.md).

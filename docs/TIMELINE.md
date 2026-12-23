# Timeline engine | AgentTimeline/1

A snapshot preserves the **external state at a recording boundary**. A branch is a name for a tip that can advance. Rolling back selects an old snapshot without changing any tip. Continue on a new branch, then switch back and resume the original. No clock, background agent or model is involved.

## Try the fork experiment

Run from a fresh checkout in a private directory. Use fresh paths for another run. Without `--keep` the demo is temporary.

```sh
/usr/bin/python3 -BS -m agentsave timeline-demo --keep lab.atime
/usr/bin/python3 -BS -m agentsave timeline log lab.atime
/usr/bin/python3 -BS -m agentsave timeline diff lab.atime first alternative
/usr/bin/python3 -BS -m agentsave timeline explore lab.atime lab.atime.html --compare first alternative
```

Open `lab.atime.html` locally. The top compares the two day-10 states. The tree shows where the active branch went next. Click a branch name to find its tip, then expand a checkpoint for notes, tasks, current values, and **new** rows. Inspection never switches the journal. The HTML is a static host report of **all branches**. It contains plaintext observations even when collapsed. Never pass it to a receiver.

| Checkpoint | Observations | What followed the first LL? |
| --- | --- | --- |
| `day4` / `@1` | `DDLL` | Unknown |
| `first` / `@2` | `DDLLDLLLLL` | D |
| `alternative` / `@3` | `DDLLLLLLLL` | L |
| `main` / `@4` | `DDLLDLLLLLD` | D |

Only row 5 differs between the day-10 records. The answer to the old question (latest reading) is L on both paths. The demo compares whole current-context packets, switches A → B → A, applies a fixed rule to each restored sequence and advances only A. `tests/test_timeline_cli.py` also drives separate processes and compares full state bytes. `diff` compares **positions**, not semantic equivalence or causation. `common` is the last shared parent-path checkpoint, even when unrelated later rows happen to match. `null` on one side means no row there.

## Run your own paths

```python
import json
from pathlib import Path
from agentsave import Timeline

state = json.loads(Path("examples/harbor.json").read_text())
update = json.loads(Path("examples/revision.json").read_text())
t = Timeline.create("harbor.atime", state).snapshot("morning")
t = t.record(update).snapshot("noon")
original = t.restore(full=True)
t = t.rollback("morning")
assert t.status()["branch"] is None
t = t.branch("wait").record({"working": "Wait for a second inspection"})
assert t.restore()["summary"]["route"] == "bridge"
t = t.switch("main")
assert t.restore(full=True) == original
pin = t.export("noon-slot.asav")
assert t.status()["id"] == pin
revision = t.backup("harbor.atime.backup")
copy = Timeline.recover("harbor.atime.backup", "copy.atime", expected=revision)
assert copy.restore("wait", full=True) == t.restore("wait", full=True)
```

**Keep the returned handle.** A Python handle reads its fixed revision. A successful edit returns a new one. `Timeline.open(path, expected=revision)` reads the named file, verifies it and requires that revision. An older handle still reads and can export or back up its old view, but cannot advance a changed file. `status()` reports the whole-journal `revision`, selected checkpoint `id`, active `branch` or null, `node`, tips, labels and counts. Retain both pins independently of the file. The same checkpoint may occur on multiple branches. Only the revision binds the navigation history. A read without an external pin checks consistency, not identity or freshness.

CLI syntax: `python3 -BS -m agentsave timeline ACTION FILE …`. Use `--help` on any action. `FILE` is always the working timeline (the **new** destination for recovery). To inspect a retained revision, add `--revision HEX`. It is required for edits to existing files, backup and recovery. Use the revision returned by the preceding operation; do not silently substitute a fresh one on conflict. For example, **only** on the unchanged demo above:

```sh
/usr/bin/python3 -BS -m agentsave timeline rollback lab.atime day4 --revision 189c400ac0cbf5b5f87c3713a18f0aa4993100639d3de617aeab9a326189c80b
/usr/bin/python3 -BS -m agentsave timeline restore lab.atime --full
```

| Action after `timeline` | Effect |
| --- | --- |
| `init FILE` or `import FILE SOURCE --expected ID` | Create `main` from [save input](../README.md) on stdin or a verified `.asav`. Python: `Timeline.import_save(path, source, expected=pin)`. An imported parent ID does not import ancestors. |
| `status FILE`, `log FILE`, `restore FILE [REF] [--full] [--expected ID]` | Read without moving. A reference is a branch, a permanent label or a numbered checkpoint like `@2`. Default: selected checkpoint. |
| `record FILE` | Trusted host only. Same stdin as `fork`: append events, optionally replace working notes or tasks. Every accepted update automatically adds one checkpoint, even for notes alone. A batch is one checkpoint, not one per event. |
| `snapshot FILE NAME`, `branch FILE NAME [REF]` | Permanently label the selection, or create and switch to a new branch without copying events. Names are case-sensitive ASCII letters, digits, `_` or `-`, letter first, 1 to 40 characters. No collisions or renames. |
| `rollback FILE REF`, `switch FILE BRANCH` | Select a detached, read-only point or reattach to a branch tip. Explicit branching is required to continue from a detached point. No deletion, no rewind of other files or actions. |
| `diff FILE LEFT RIGHT`, `explore FILE OUT [--compare LEFT RIGHT]`, `export FILE OUT [REF]` | Compare states, generate a private HTML map, or publish a self-contained `.asav` at a fresh path. An export carries no branch registry. |
| `backup FILE OUT`, `recover NEWFILE BACKUP` | Create a separate verified copy or restore it under a new name. Recovery requires the **original** revision. Preserve the damaged file. |
| `handoff FILE TOPIC --expected ID` | Same selectors and packet budget as [handoff](HANDOFF.md), selected node only. Add `--revision` to bind the branch as well. |

## Isolation and controlled inheritance

`Timeline.handoff(topic, expected=pin, ...)` projects only the selected state via a temporary private `.asav`. The host has already replayed the journal. Packet row counts describe only the subsequent checkpoint operation. Give a fresh receiver just `packet.payload`, not the host, paths, other branches, past chat, cached retrieval results or credentials. This protects logical selection, not OS isolation. For proposed receiver events use `Timeline.accept(draft, approved=digest)` on the intended handle. It checks [proposal bytes and parent](HANDOFF.md) before recording. Never let a receiver call trusted writers.

For deliberate cross-branch transfer, preview exactly the donor observations to import. After the rollback example the selected target is day 4. This previews bringing row 5 into a new path:

```sh
/usr/bin/python3 -BS -m agentsave timeline preview lab.atime combined alternative 5 --at 2040-03-12T12:00:00Z
```

`preview` returns one canonical `AgentInheritance/1` JSON line. Inspect target and donor IDs, donor rows, original records, replacement values, new events, branch name, revision and resulting child ID. Keep the SHA-256 of the approved bytes including LF separately. To proceed, use `merge` instead of `preview` with the same arguments plus `--approved HEX --revision HEX`. Python equivalents: `draft = t.preview(name, donor, rows, at)` and `t.merge(name, donor, rows, at, approved=digest)`. Do not automate approval. Changed drafts or revisions fail. Merging creates and selects a **third branch** from the selected state, including from a detached selection. Neither input tip moves.

This is selective append, not automatic belief reconciliation. Choose 1 to 16 strictly increasing 1-based donor rows beyond the shared checkpoint. Donor notes and tasks do not transfer. Each event keeps the topic and value, uses the time acquired (no backdating), records `inherited:CHECKPOINT:ROW` as source and embeds the original canonical event JSON in its reason. Normal event limits apply, including after escaping. Last selected value per topic wins. Inherited rows cannot themselves be imported this way. No global duplicate detection. A timeline handoff refuses a bare current value if its latest source is inherited: request `--evidence`. Ordinary `.asav` summaries do not carry provenance; ask for the evidence there too. An approval binds data, not the truth or origin of a report. A trusted author could fabricate a journal or source.

## Warm edits and grouped recording

Keep the returned Python handle. An edit extends its validated graph instead of replaying
old checkpoints. Existing nodes are shared internally; branch tips and labels are copied.
The change still checks the on-disk revision under lock. For updates ready together use
`t = t.record_many([{"working": "Inspect"}, {"working": "Report"}])`. A nonempty list
produces the same journal bytes and intermediate checkpoints as separate `record` calls,
with a single publication. A validation error publishes none of them. There is no durability
between updates within the batch. Keep separate writes for separately acknowledged work.
The same stale-write and late sync rules apply. No new file format or CLI option.

Run `/usr/bin/python3 -BS -m experiments.scaling` to count checkpoint encodes and bytes
passed to journal replacement. For a 112-node journal, one more observation required
113 checkpoint encodes on `34399d3`, now 1 on a warm handle. Reopening still requires
113. That 139-byte increment still publishes 15,742 bytes. For 64 short working-note
changes, separate writes published 110,976 bytes versus 3,246 grouped, excluding creation,
with byte-identical final files. These are application bytes, not disk traffic or timings.
Each new state still encodes its full history. Cold open, per-command CLI replay, full-file
checking and replacement remain scaling limits. The benchmark's `measure()` also runs
against the old library; `burst()` needs the new API.

## Storage, failure and limits

`AgentTimeline/1 ` plus lowercase SHA-256 and LF precede one [canonical](FORMAT.md) JSON array line. The digest covers the magic including space and the array line including LF. The root stores `state` and `parent`. Later entries store navigation, labels, updates and inheritance selections. Replay reconstructs and validates each state using the original checkpoint encoder. State IDs are derived, not stored summary caches. Common history is stored once. This is **incremental storage, not incremental disk I/O**: opening replays the whole journal, including siblings, and each edit writes a new complete file. Bounds: 64 MiB array line, 1,024 total steps including navigation and root, 256 state nodes, 128 MiB cumulative reconstructed checkpoint bytes, 16 MiB rendered report (raise with `Slot` scenes: one node per scene). No eviction. Reserve room for navigation; a full journal can still be read, backed up and exported. Start a new file from a chosen export to continue, retaining the old journal for earlier paths.

Use a trusted private local Linux directory and synthetic inputs. Cooperating writers lock the parent directory, compare the revision, sync a private temporary file, atomically replace only the matching timeline and sync the directory. Other outputs use create-if-absent publication. An error after publication may leave a complete new revision. Reopen and inspect before retrying. A crash can leave private temporary files. No protection against a hostile directory, simultaneous modification of input objects, noncooperating writers, arbitrary file replacement or power loss. These plaintext files are not authenticated or encrypted.

A damaged shared journal can block **all** branches. `backup` creates a new file with `AgentBackup/1` plus LF followed by the exact timeline, then reads it back. Keep this and its expected revision separately protected, preferably on different storage from the working file. A second file on the same disk does not protect against device loss. Recovery validates the entire copy against the externally retained revision, publishes to a new path and reopens it. The tests remove a decisive row and reject another valid backup with the same answer but a different reason. There is no automatic recovery of changes newer than the backup. Model behavior, unsaved information, external actions and shared memory services are outside this boundary.

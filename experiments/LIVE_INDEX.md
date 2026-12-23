# Can an index make individual writes cheaper?

**Keep `Segments.record` for immediately visible updates.** On both test
histories the checked index reduced event validation work but increased file
reads and publication. The shortcut that avoided those reads advanced a
branch whose original observations could no longer be fully restored.
This experiment changes no storage API. [Group writes](../docs/APPEND.md) remain
an option when visibility can wait.

## Reproduce

From the project root, on Linux with Python 3.14 and the standard library:

```sh
/usr/bin/python3 -BS -m unittest discover -s tests -v -p 'test_live_index*.py'
/usr/bin/python3 -BS -m experiments.live_index_cost
```

The program creates temporary stores, accepts no data paths and prints JSON.
Do not use its private helpers with real saves. The study uses the same two
112-observation histories as the [group experiment](../docs/APPEND.md): repeated
and mixed reasons, tied times, explicit corrections, one new event per call.
Each arm publishes all 112 heads separately. A pass required fewer cumulative
data opens **and** input bytes, equal outputs and refusal before advancing on
missing or changed prior rows or nodes.

## The design tested

`record` uses the ordinary writer on a retained handle. `strict` begins with
full verification of a pinned loose branch. It records the revision, checkpoint,
node length, context delta, ordered event index entries and values, not sources
or reasons. Immutable files hold contiguous ranges of that metadata. For example,
13 nodes use ranges of 8, 4 and 1. Appending the next node merges the trailing
1 with the new entry and leaves 8 and 4 alone. A small, separately pinned
directory binds the branch, revision, count and ordered block hashes. This is
sensitive derived data, not a backup. No cleanup of obsolete files in this trial.

Each indexed call starts from the independently held revision and directory pin.
Under the ordinary writer lock it checks the actual head and reads and hashes
the directory and active blocks. It reconstructs the index in memory. `strict`
also checks the bytes of **every** preceding loose node and row against their
previously validated digests. It validates additions, encodes the next canonical
manifest, stages the new row and node, publishes the merged block and directory,
and checks the new bytes before replacing the branch head. The study retains
both returned pins outside the files. It does not implement durable custody of
those pins or accept a directory supplied as its own proof.

`skip` is a negative control. Only inside the disposable benchmark, it removes
one check: rereading the old loose files. A correct index still says what used
to be there. It cannot establish whether an unread file is intact now.

## Cost of 112 visible updates

Counters matched across inputs. Totals include the initial index build and
readback of newly staged files for both experimental arms. They exclude common
empty-root creation (254 bytes published, five syncs), separate reader probes,
export and the independent end-of-run rebuild.

| Arm | Opens | Input B | Event checks | Full encodes | Manifests | Manifest B | Published B | Syncs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| record | 12656 | 5481902 | 18760 | 224 | 224 | 1338776 | 105783 | 672 |
| strict | 13591 | 7347163 | 112 | 1 | 113 | 675329 | 245098 | 1124 |
| skip | 1047 | 1872765 | 112 | 1 | 113 | 675329 | 245098 | 1124 |

The strict design used 34.0% more input bytes. The shorter path saved 91.7%
of opens and 65.8% of input bytes by omitting checks. The difference between
the two index arms is exactly 12,544 reads of earlier rows and nodes. Both
still read growing metadata and serialize a full manifest per update. Cumulative
work on those bytes remains quadratic on this fixed-size workload.

| Operation | Opens | Input B | Published B | Syncs |
| --- | ---: | ---: | ---: | ---: |
| Initial build | 4 | 587 | 333 | 4 |
| Last record | 224 | 97651 | 949 | 6 |
| Last strict | 232 | 127688 | 1552 | 10 |
| Last skip | 9 | 30104 | 1552 | 10 |
| Rebuild at tip | 231 | 127405 | 28872 | 10 |
| Cold verification at tip | 226 | 98533 | 0 | 0 |
| Warm view at tip | 0 | 0 | 0 | 0 |
| Cold verification after every write | 12880 | 5580181 | 0 | 0 |

A fresh full open after every `skip` would bring the combined cost to 13,927
opens and 7,452,946 bytes. It detects a problem **after** publication. A warm
view copies already loaded state and makes no check of the files. On intact
fixtures all intermediate head and checkpoint pairs, final loose file bytes
and exported saves matched the ordinary path. Rebuilding from the intact
originals reproduced the index pin and all active file bytes.

| Retained files | Count | Payload B | Allocated B here |
| --- | ---: | ---: | ---: |
| Loose store | 226 | 98533 | 925696 |
| Additional cache including obsolete files | 226 | 139315 | 946176 |
| Fresh rebuild alone | 5 | 28872 | 36864 |

Opens count successful data-file readers, including index files, not directories,
metadata calls or temporary writers. Inputs are complete files in these trials.
Checks count `schema.event` calls, not all parsing or hashing. Publication includes
replaced heads, blocks and index directories. Syncs count file and directory
`fsync` calls. Allocation uses reported file blocks times 512, excluding directory
space. Neither allocation nor these application counters measure latency, physical
I/O, process memory or performance beyond the tested limits.

## The counterexample

After D and then L, change only the original reason, preserving its length and
value. Try to record a correction back to D. Repeat with the old row deleted,
the root node changed and the root node deleted, each on a fresh copy.
`record` and `strict` refused all four changes before moving the head. `skip`
published all four. Full open and index rebuild failed in all twelve damaged
cases. Restoring the exact bytes held outside the test store recovered D, L
on a refusal and D, L, D after an advance. Neither a correct final D nor the
index replaced that lost history.

A broken index itself is a different failure. Refuse it; rebuild in a new
location only after full loose validation against a trusted revision. An
interrupted write may leave unreferenced files or a changed head without a
returned pin. Reconcile against an independently established outcome before
continuing. This study assumes stable private directories and cooperative
writers. It does not test power loss, joint rollback, source authority or
model behavior.

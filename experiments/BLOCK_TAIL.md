# Individual writes with compressed originals

**Keep this as an experiment.** On both synthetic histories the 16-node layout
reduced file opens and input bytes while publishing every observation. It also
rewrote old material at block boundaries, and still did all the historical event
checks. There is no new writer in `agentsave/`. Keep using `Segments.record`
for individual updates and [grouping](../docs/APPEND.md) only for joint visibility.

## What changed in the experiment

The previous [index test](LIVE_INDEX.md) showed why an old receipt could not
stand in for the current bytes. Here the pages **are** the originals. A store
contains only a `main.head` file and immutable `AgentPages/1` pages. It starts
with a root node. Each append makes one new single-node page unless the new node
completes a group. Then it makes one page containing the new node and the
preceding tail, newest node first, with rows in each node still in forward order.
Those old singleton files remain on disk. The current head no longer needs them,
but a historical reader might.

Under the usual cooperative writer lock, check the caller's revision, follow and
validate every active page, enforce the layout, reconstruct the prior checkpoint,
apply the update and encode the successor. Publish the new page without replacing
an existing one. Read back its bounded, inflated contents and compare with the
intended bytes before replacing the head. No remembered index or loose originals.
A file name binds the newest node, not the page width or compressed encoding.
The lab fixes width per run; it has no persisted mode or migration mechanism.

## Reproduce

Run in the project root with disposable temporary space. The benchmark creates
and syncs many files. These results use Linux, `/usr/bin/python3` 3.14.10,
zlib runtime `1.3.1.zlib-ng`. Codec and filesystem differences can affect counts.

```fish
/usr/bin/python3 -BS -m unittest discover -s tests -v -p 'test_block_tail*.py'
/usr/bin/python3 -BS -m experiments.block_tail_cost
```

`lineage_cost.fixture` supplies 112 one-row writes after an empty root. Each
row has a 512-character repetitive or mixed reason. Timestamps tie. Corrections
include D → L → D. For each input, each of five page layouts matched the loose
reference at all 113 prefixes: actual visible head, revision, checkpoint,
ordered events and byte-for-byte `.asav` export. Each arm also checked all 112
final explicit-family lookups against forward input. These are storage tests.

### Cumulative writer work

Creation and independent reader probes are separate. Input includes every
successful data-file open, including staged-page readback. Publication counts
new file bytes including replaced heads. It excludes directory entries and
filesystem overhead. The record control uses its ordinary retained handle.

| Layout | Opens | Repeat input B | Mixed input B | Repeat published B | Mixed published B | Syncs |
|---|---:|---:|---:|---:|---:|---:|
| record | 12656 | 5481902 | 5481902 | 105783 | 105783 | 672 |
| w1 | 6552 | 1885454 | 3629050 | 40410 | 71269 | 448 |
| w4 | 1932 | 1129787 | 2834978 | 50936 | 103586 | 448 |
| w8 | 1358 | 1012142 | 2732720 | 52279 | 108940 | 448 |
| w16 | 1407 | 1011259 | 2761891 | 52939 | 112043 | 448 |
| w16_level0 | 1407 | 5702701 | 5702701 | 199911 | 199911 | 448 |

The primary width 16 saved 88.9% of opens, 81.6% of repetitive input and 49.6%
of mixed input. Mixed publication rose 5.9%. With compression disabled (level 0),
the same grouping read more bytes than ordinary writes. Width 1 combines each
node with its own rows but never groups nodes. Width 8 had the fewest cumulative
opens here. At observation `i`, the writer opens `i // width + i % width` active
pages, the head and the new page. A wider group also means a longer possible tail.

Every layout replaced the head 112 times, called the event validator 18,760 times
and performed 224 full encodes with 1,338,776 manifest bytes. Width 16 compressed
189,719 input bytes and inflated 5,664,117 bytes. The repeated historical work
still grows quadratically for these fixed-size rows. These counts do not measure
CPU time, physical I/O, latency or scaling beyond the current 128-node limit.

### Mixed history: cost outside the headline

| Layout | Retained B | Inactive B | Allocated B | Cold opens | Cold B | After each B |
|---|---:|---:|---:|---:|---:|---:|
| record | 98533 | 0 | 925696 | 226 | 98533 | 5580181 |
| w8 | 101677 | 55400 | 466944 | 16 | 46277 | 2677320 |
| w16 | 104780 | 59379 | 495616 | 9 | 45401 | 2702512 |

Retained includes the current head and all superseded files before any optional
index or reference packing. Allocated is `st_blocks * 512` summed over files.
Cold means opening from the held revision, not emptying the OS cache. After each
is the sum of separate opens after the 112 publications, not writer input. Warm
`restore()` from the final verified handle opened no files. Initial creation
published 254 bytes for record and 241 for width 16; the latter also read 174.

| Mixed step | Opens | Input B | Published B | Inflated B |
|---|---:|---:|---:|---:|
| w16 close 111 | 23 | 53370 | 6522 | 110755 |
| w16 tail 112 | 9 | 45401 | 642 | 98466 |
| record pack | 226 | 98533 | 45334 | 0 |
| w16 index build | 9 | 45401 | 1601 | 98466 |
| w16 index rebuild | 9 | 45401 | 1601 | 98466 |
| w16 query 2 | 3 | 7797 | 0 | 13343 |
| w16 query 56 | 5 | 14811 | 0 | 28266 |
| w16 query 96 | 9 | 46427 | 0 | 97584 |

The reference requires packing before [lineage lookup](../docs/LINEAGE.md). The
width 16 writer already had the same active grouping and produced the same
index pin. A scattered family can cost more to read than the full archive.
A selective result still says `archive: not_checked`.

## Damage and limits

For each fixture the damage probe challenges all seven active full pages and
the singleton tail, one file at a time. Change a reason without changing its
length or final answer, remove a page, or truncate its stream. In all 48 cases
append refused before the head moved and the packed reader refused. Restoring
the original bytes restored the history. Removing all 105 superseded files in
each disposable copy still allowed the current branch to advance. This does not
establish safe deletion for other readers, held revisions or branches.

A valid alternative grouping can reproduce the same history yet fail the fixed
layout check. The tests also exercise duplicate originals, multi-row changes,
empty nodes, stale writers, sync failure and conflicting staged bytes. Page loss
can make several observations unavailable together. The loose writer, branches
and loose repair APIs cannot operate on a page-only archive as if it were loose.
No automatic repair, GC, power-loss guarantee, source authority or protection
against concurrent out-of-band edits is implied. Before considering integration,
measure elapsed time and CPU including block closures and compare restoration
from independent approved evidence with ordinary loose recovery.

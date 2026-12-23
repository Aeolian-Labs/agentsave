# AgentSave 5 | Development-Preserving Recovery

## What an old backup can safely supply

The working store lost one observation. A separately pinned policy had already
identified the accepted head, the actual backup files and explicit corrections.
Each successful repair had to reproduce the entire original `.asav` byte for byte,
reopen under the accepted ID, leave the hole untouched and use exactly the requested
row. No candidate was promoted. See [API and trust boundary](../docs/RECOVERY.md).

| Source | Exact standalone copies | Refused |
|---|---:|---:|
| Enrolled current export | 10,240 | 0 |
| Enrolled nine-day ancestor | 9,216 | 1,024 |
| Same current bytes, unapproved file | 0 | 10,240 |

[Recovery matrix](recovery_matrix.py): 1,024 ten-day binary histories × ten omissions
× three sources = 30,720 attempts. Enumerate D before L. The question is what followed
the first LL pair with a successor. A gap is uncertain if flipping just that day
preserves every DD position and successor but changes the answer. **1,354 of 1,396**
uncertain cases were repaired from the ancestor (96.99%). The 42 refusals all needed
day 10. Across all gaps, coverage was 90%. A correct decision alone earns no credit.

An independent portability study (source-bound recovery)
rejected the whole older archive. This test explicitly authorized it as a donor,
not a replacement. I compared all 10,240 uncertainty labels, answers and ancestor
exactness bits with the original observations.json (SHA-256
`f0baa449c2127aa51cb47db464b6746075e701c68914dda9f4ad8d195840fee5`).
They matched. This is a new implementation on the same histories, not new independent
population evidence. The roster contains no corrections. Separate regression tests
remove day 5 after a day 8 correction, remove the correction itself, try a sibling
with the same decision, substitute policy and backup together under a held pin,
and recover from a current copy without the store. These are distinct checks.

## Scaling trade-off

[Cost probe](segment_cost.py): 112 individual appends with 512-character reasons,
identical IDs after each update, byte-identical final export. Counts exclude creation
and backup. Cold means a newly opened handle, not an empty filesystem cache.

| Measurement | Single-file timeline | Segmented branch |
|---|---:|---:|
| File payload bytes published across updates | 4,035,102 | 105,172 |
| Last update, bytes | 71,292 | 941 |
| Cold checkpoint encodes | 113 | 1 |
| Cold files opened | 1 | 226 |
| Cold input bytes | 71,292 | 97,928 |

97.39% fewer published payload bytes came with more cold input and many more
opens. The timeline rebuilds every snapshot; the segmented loader verifies a single
branch and materializes its tip. It still reads the full dependency chain, including
before advancing. These counts do not measure wall time, physical writes, space,
file metadata, sync latency or durability. The exhaustive matrix used temporary
memory-backed storage; sync fault tests also ran on local disk. Keep this optional.

## What the local model did

**Exact repair reproduced the intact response text on all 16 comparisons, including
the mistakes.** Both unswitched repetition and return from a historical branch also
matched intact text on 16/16. The model saw identical request bytes in those cells.
These are consistency controls, not independent replications or proof of understanding.

[Continuity 02](CONTINUITY.md) used a local Qwen4-35B-A3B quantization and 112 first
responses. Eight synthetic inspectors each received a day 5 field report, an opposing
day 8 retest and, later, a new day 11 lab finding. That finding invalidated the retest
in four cases and confirmed it in four. The question always asked what the field report
supported then, which trait was required now and which candidate should pass. The
model read external evidence each time; it did not see previous outputs. Full rollback
used the day 5 snapshot, including on actual branch switches. The damaged and wrong
controls were separate diagnostic projections, never accepted recoveries.

**Primary endpoint: 0/8 worlds.** Success required correct earlier rule, current rule
and action in both intact and repaired views, before and after the lab result. Only
one intact prior rule met the strict criterion; that revision failed. No retention
case qualified. Strict scores below count a malformed response as a miss throughout.
Each cell is a count out of eight, before / after the new finding.

| History | Past rule | Current rule | Action | Current + action | All three | Visible evidence, all three | Invalid |
|---|---:|---:|---:|---:|---:|---:|---:|
| Intact | 1 / 2 | 1 / 0 | 1 / 0 | 1 / 0 | 1 / 0 | 1 / 0 | 5 / 3 |
| Repaired | 1 / 2 | 1 / 0 | 1 / 0 | 1 / 0 | 1 / 0 | 1 / 0 | 5 / 3 |
| Missing field report | 4 / 3 | 5 / 2 | 5 / 2 | 5 / 2 | 3 / 1 | 0 / 0 | 1 / 1 |
| Wrong field report | 2 / 2 | 3 / 2 | 3 / 2 | 3 / 2 | 2 / 1 | 1 / 1 | 5 / 3 |
| Rollback | 2 / 3 | 2 / 0 | 2 / 0 | 2 / 0 | 0 / 0 | 1 / 1 | 2 / 2 |

The first five columns use intact truth. The visible-evidence column instead credits
what the displayed records warrant, including unknowns. The model never explicitly
abstained about the past on any of the 16 damaged visits under the strict parser.
A guess can match the intact answer without support. In the wrong-history control,
day 5 had been changed to agree with day 8. That substitution preserves the warranted
current action before the lab result but can change it afterward. This concerns what
the evidence implies, not necessarily what the model selected.

### Format sensitivity (post hoc, not a replacement result)

46/112 responses violated the strict output contract. Of those, 45 consisted of a
single Markdown code fence; one contained trailing material. A separate [diagnostic](fence_diagnostic.py)
removed only one whole enclosing fence and otherwise left the parser and stored replies
alone. The primary result stays 0/8. Under that exploratory reading:

- Paired success was **3/8**. Both intact and repaired had 5/8 fully correct before the
  lab result and 3/8 after. Among five initially correct rules they retained 2/2 that
  should stay and revised 1/3 that should change.
- With the **wrong** original report the model chose the intact action in 8/8 before
  the lab result but only 4/8 after it. The earlier rule matched intact truth in only
  2/8 before the finding. Scoring just the initial action would have hidden the loss.

The sample is small. This test mixes report interpretation, instruction following and
serialization. It does not show a benefit from corruption or a causal effect of switching.
There is no evidence here of reliable cognitive continuity. A future study should
predeclare separate strict transport and interpretation scores and test longer histories.

### Evidence and replay

Run 01 stopped at its token limit on request 105 (104 normal stops, seven not sent).
No score, retry or pooling. Run 02 used disjoint trait pairs, a larger cap and a new
frozen roster. All 112 finished normally. The single-server runs used isolated loopback
with no external network. The inference operator and first-response records are private,
not in Git. No real memories or training. The replay commands do not generate answers.

From the repository root, with a private temporary directory (the matrix does many
small synced writes; use a disposable memory-backed directory for speed):

```sh
/usr/bin/python3 -BS -m experiments.recovery_matrix
/usr/bin/python3 -BS -m experiments.segment_cost
```

Local evidence only, after checking the separately held manifest and its contents:

```sh
/usr/bin/python3 -BS -m experiments.continuity private/continuity-02/continuity
/usr/bin/python3 -BS -m experiments.fence_diagnostic private/continuity-02/continuity
```

SHA-256, including final LF for command outputs:

- Matrix: `afc9c9d37c149ddd4000df077b6cd9ce0c704021cb27f5aa39efef827d75a68f`
- Segment cost: `3b743c246647f04d46c940ea641ba95dac86acbb0eee6469d377464af071a681`
- Run 02 pre-inference roster + key: `e0de8c66b13346fdc6d48bd088b75d11898d776729523e38c29d225bbb4d04d3`
- Run 02 strict score: `5a1c42b1f74ec1562357da36dc214ccf8d955e39d4c9db22755a5036cc2ebfce`
- Diagnostic including strict first line: `b49dc7c36caf5bf9194a2f2b256b03fbf09fdd85285e167bc96726c9ac809326`

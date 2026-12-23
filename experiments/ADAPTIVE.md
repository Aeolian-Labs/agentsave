# AgentSave 6 | Adaptive Judgment and Long-Term Memory

## Can the same diagnostic catch another wrong history?

Asking “Did the first two readings agree?”
separated all 90 remaining substitutions in the ten-day development set. It also
separated all 450 on twelve days with one edit. With two changed days on the
same length it separated **none of 62**. Comparing days 1 and 3 instead exposed
all 62. Changing both members of a pair can preserve their agreement.

The development cases follow an earlier portability record, including its DD
position/successor index, LL decision, and 32 first-successor questions. The new
code enumerates **hypothetical wrong insertions**. It never admits them as repairs.
The [protocol](PROBES.md) was fixed before scoring the longer histories. “Left”
counts offers still indistinguishable, so smaller is better. The first two rows
are development and fitting; the others evaluate transfer.

| Days, changes | Directed offers | Familiar matches | Left after 32 | Left after 1:2 | Left after fixed four | Adaptive comparisons in order | Left |
|---|---:|---:|---:|---:|---:|---|---:|
| 10, one | 9,216 | 1,462 | 90 | 0 | 0 | 1:2 | 0 |
| 12, one | 45,056 | 7,900 | 450 | 0 | 0 | 1:2 | 0 |
| 12, two | 225,280 | 13,918 | 62 | 62 | 0 | 1:3 | 0 |
| 14, one | 212,992 | 39,938 | 3,532 | 1,536 | 1,536 | 1:13, 1:2 | 0 |
| 14, two | 1,277,952 | 78,516 | 1,054 | 766 | 512 | 1:12, 1:2 | 0 |

Across the last three groups the learned fixed panel (1:2) left 2,364 of 4,648;
the fixed four left 2,048. Greedy selection refits to each group's residual pairs,
including the new ones. It saw the competing histories and used at most two
questions per group. In the 14-day sets the first adaptive question left 254
single-change pairs or 48 double-change pairs, then 1:2 separated the rest. Its zero residual is an in-sample coverage result, not
held-out prediction. I checked the counts with a separate enumeration using
explicit edits and a reverse scan. The counts include both directions. No
value-only panel can recover an erased change back to the same value. The tests
measure deterministic distinctions, not whether a model answers correctly.

## What permission survives a reversal?

[Guarded API](../docs/GUARDED.md). The original grant could not be reused for a correction
or a return to the earlier value. With explicit approval for the latest version,
restoring the first observation preserved both edits. An unrelated withdrawal left
that approval valid, including for a previously published copy. Withdrawal of the
actual grant blocked both guarded repair and guarded reopening.

`experiments.witness_cases` exercised all four initial two-symbol inputs. Each
made three exact copies (including a repeated use, not three independent cases)
and verified eight refusals covering superseded versions, wrong row, revocation,
missing witness and inconsistent pins. Replaying the old permission **and** its
old pin was blocked by the current witness. Rewinding that witness as well allowed
an obsolete recovery in **all four** limit controls. This tests separate local
files, not separate hardware, an authenticated issuer, or hostile host resistance.

## Cold storage cost

112 one-row updates, the same checkpoint boundary as Milestone 5. The second
fixture changes the 512-character repeated reason into deterministic mixed hex.
Both compared the complete restored state and byte-identical standalone export.
The opt-in pack groups at most 16 nodes, validates the loose store first, and
retains it. Sizes below are bytes. Allocation is the sum of file `st_blocks` times
512 on the test filesystem, excluding directories, not device write traffic.

| At the final boundary | Loose | Pages, repeated | Pages, mixed hex |
|---|---:|---:|---:|
| Cold opens including branch head | 226 | 9 | 9 |
| Cold file bytes | 97,928 | 15,111 | 45,570 |
| Checkpoint encodes | 1 | 1 | 1 |
| Additional page files | 0 | 8 | 8 |
| Additional payload | 0 | 15,044 | 45,503 |
| Additional allocated file bytes | 0 | 32,768 | 61,440 |

Loose files occupied 925,696 allocated bytes. The first pack cost **another 226
opens** and validation. No measured latency claim. In a separate 18-update test, the packed copy could
still export the exact state with every loose row and node removed. Damage to a packed
tail spared an independent sibling; deleting a shared page broke a dependent
packed read while the loose store remained usable. Saving at every update would
retain many partial pages. Use explicit boundaries and preserve separate backups.

## Does asking the question improve a local model’s decisions?

**Unscored.** The [delayed dispatch protocol](DELAYED.md) compares a direct
route and carrier decision with the same decision plus a question about days
1 and 2. Eight fictional depots have paired histories differing only on day 1.
At days 24, 36 and 48 a later order can override the early rule, lose its
force or be reinstated. Each prompt gets the complete sequence of readings.
The intended comparison requires both branches correct at all three visits.
It distinguishes raw JSON, interpretation after at most one whole Markdown
fence, the inferred route and the carrier actually chosen. No similarity scoring.

- Run 01: local Qwen4-35B-A3B returned 48 normal finishes. Request 49 hit
  the 256-token cap. The other 47 were not sent. Kept separately, unscored.
- Run 02: changed labels and weather, kept the same decision rule and fixed
  a 1,024-token cap for all 96 new requests. The server exited before readiness.
  The startup receipt records **zero** attempts and there are no request or reply
  files for that startup. The cause is undetermined. No replies were pooled,
  no partial score was computed, and the complete 96-request roster remains
  unexposed. The deterministic findings above do not resolve this comparison.

## Reproduce the offline checks

From the project root on Linux with Python 3.14, synthetic data only:

```sh
/usr/bin/python3 -BS -m experiments.probes
/usr/bin/python3 -BS -m experiments.witness_cases
/usr/bin/python3 -BS -m experiments.page_cost
/usr/bin/python3 -BS -m unittest discover -s tests -v
```

The first three commands generate their own inputs. SHA-256 of their JSON stdout,
including the final LF, on this machine (allocation and compression may vary):

- `probes`: `844d14c0d7dc254c430a81d855786cf7d6397bd3a04a9678cbaea8b61a2f61bd`
- `witness_cases`: `abe843d214d4f4cbae97b77a087fd68c47381db29cee36d099ee985d18aa0dd6`
- `page_cost`: `b35ac8e047cd8483eba109d8ee86c916c2ce61131a4c35767073d69a3580913a`

The [scorer](delayed.py) runs offline. Its tests use constructed answers to check
that a correct route with the wrong carrier loses credit, and that an incomplete
roster is rejected. They do not run an LLM. Local evidence stays out of Git.
Run 01 private manifest SHA-256: `6876a8accc7694d0d1edc4442d68a37823b95c8a95908aba9b32bff798472b2c`.
Run 02 ordered roster with wire digests and expected fields: `06e5980803267e2a2f56148d764a6404d05dcb90fd0f131272c9ec52c6c78a84`.

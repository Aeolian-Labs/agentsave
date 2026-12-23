# Delayed dispatch | frozen protocol, run 02

Test whether asking about agreement of the first two observations helps a local
model use them when a later override is voided. The question was found **after**
examining 0058. This prospective test uses different tasks, histories and scores.

Eight fictional depots, two verified branches per depot differing only on day 1.
Original day 1 and 2 readings imply a route. Day 12 overrides it. Observe at
24 days, then after a ruling on day 36 and the opposite ruling on day 48. Four
depots void then validate, four validate then void. Each pair has one path on
which voiding matters and one on which it does not. Vary order route, second
reading, carrier ID mapping and display order; features need not be independent.
Compare direct route and carrier with a prompt also requesting the early relation.
No replies saved into a branch. Reopen by revision at each visit, project all
observations as day and value. Check an independent formula against the wire log.
Alternate arm and branch order. The code fixes the exact order and wording.

One local Qwen4-35B-A3B quantization, greedy CUDA, seed 137, context 4096, thinking,
MTP and prefix cache disabled, 1024 completion tokens. 96 first responses only,
no retries. Abort and preserve without scoring on unavailable, capped, empty,
missing, mismatched or incomplete responses. Keep raw requests, returned text,
metadata and pins local. Replays are offline checks, not extra generations.

Strict format: raw JSON, exact unique field set and allowed values including `?`.
Interpretation: allow just one whole Markdown fence via the existing unwrap,
then the identical schema. Nothing inferred. Report both. Primary comparison:
number of depots with correct route AND carrier on both branches at all three
visits, by mode under interpretation. Invalid and unknown miss. Same-field accuracy
is diagnostic only so both modes have the same primary target. Report format,
route, pick, joint per phase, and current-route retention vs revision conditional
on a correct preceding route separately. No post hoc winner substitutions. One
small repeated-measures task, not causal attribution to a single prompt token,
spontaneous learning or live migration. The extra question changes output work.
### Prior abort and scope

Run 01 had 48 normal finishes, then one length stop at token 256 and 47 unsent.
It remains sealed and unscored. Run 02 changes the weather series and depots,
not the outcome rule, and uses a uniform higher cap. It is a new roster under
the same task design, not an independent task replication. No run 01 requests
reissued; do not pool. No additional run if this roster fails.


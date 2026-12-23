# AgentSave | development plan

Preserve a small working state and the original dated observations behind it.
An old answer is not a substitute for evidence when the question changes.

## 1. Local checkpoints (implemented)

- Save synthetic external state to a new, self-contained file. Restart in a clean process.
  Preserve identity text, working notes, outstanding tasks and dated evidence. No implicit execution.
- Derive current judgments from ordered events. Show equal summaries with different answers
  to a revised question about a field observation. Retain the reason and source. Compare with
  replay and handle no qualifying match explicitly.
- Verify all records separately from answering a question. Fail on changed required evidence;
  a missing unused record must not receive full-restore credit even if a query still works.
- Allow independent children of one checkpoint without overwriting it. Let a caller pin an
  expected checkpoint to catch substitution. Test invalid input and interrupted publication.
- Deliver Python API, CLI, reproducible demo, documented limits, tests and a clean Git replay.

## 2. Bounded offline host handoff (implemented)

- Pass only a requested summary or an original observation to a fresh offline receiver.
  Require a checkpoint pin, bound the actual UTF-8 bytes and refuse partial packets.
- Verify the entire archive for optional restart context. Test missing required and unrelated
  evidence separately. Never interpret stored tasks as permissions.
- Trace exact receiver inputs. Compare with forward replay, reuse of the previous answer,
  an unchanged answer and an irrelevant history change. See [Host handoff](HANDOFF.md).
- Keep proposed changes inert until the host accepts a specific reviewed event against a
  specific parent. Publish a child without changing that parent. No model or real memories.

## 3. Timeline engine (implemented)

- Keep named slots and automatic per-update checkpoints on a shared delta history.
  Detach on rollback, resume either branch, reject stale writes and export exact `.asav` files.
- Compare full state and original rows. Test the same question on two paths with identical
  current packets. Cold-switch A → B → A, continue just A, and inspect the offline HTML tree.
- Recover from a pinned independent copy. Reject a replacement that preserves the answer
  but changes the underlying evidence. Preserve damaged files and both original tips.
- Make cross-branch inheritance explicit, reviewed and attributable on a new branch.
  See [Timeline engine](TIMELINE.md) for limits, the CLI, Python API and replay experiment.

## 4. Paired local model and warm writes (implemented)

- [First study](../experiments/RESULTS.md): test matched starts, one changed outcome,
  independent notes, repeated returns and an audit. Separate correct rule, action,
  repeatability and revision. The model missed the full transfer criterion.
- Reuse verified nodes for warm edits. Batch multiple checkpoints per publication while
  preserving existing files, pins and replay semantics. Measure encodes and bytes separately.

## 5. Development-Preserving Recovery (implemented)

- [Segmented branches and recovery](RECOVERY.md): immutable observations and deltas,
  small replaceable heads, external acceptance, approved backup objects and linked
  corrections. Repair to a new standalone checkpoint without reverting its later state.
- [Measurements](../experiments/RECOVERY.md): exhaust the 0057 ten-day gap roster,
  compare publication and cold-load work, then distinguish history, rule, action and
  response to unseen evidence in five local-model conditions. Keep the projects independent.

## 6. Adaptive Judgment and Long-Term Memory (implemented; model study unscored)

- [Guarded recovery](GUARDED.md): per-row grants, explicit current correction versions,
  separately retained permission witness, revocation and guarded readback. Keep the
  synchronized rollback control and the original standalone and segmented APIs.
- [Experiments](../experiments/ADAPTIVE.md): refit questions on residual pairs, compare
  frozen transfer to longer histories, separate format, interpretation and behavior.
- Pack a pinned branch into immutable pages. Measure read amplification, allocation,
  validation and failure isolation without deleting the original observations.

## Open questions

Keep the store optional. Test witnessed recovery across independent failure domains
before claiming durability. Do not raise limits or migrate a live agent based on
synthetic results.

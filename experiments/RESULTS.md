# Can a switched timeline recover a developed judgment?

**Result: 0 of 8 pairs met the full criterion.** Two pairs developed different, correct
judgments. One pair recovered both distinct rules on every return, but the model still
made the same choice on both branches. This experiment did not establish reversible
cognitive development.

## One case that separates a rule from an action

Exactly one word predicts whether a shipment passes. In world 5 (index 4), `soft fragrant`
passed and `firm plain` failed on both branches. `soft plain` passed on one branch and
failed on the other. Then `fragrant soft` passed on both. The inferred rules were **soft**
and **fragrant**, respectively. After both development servers exited, a fresh server
saw only the selected trials. Now it had to choose the **failing** item:

| Trial 3 | Rule recovered, 3 visits | Correct choice | Chosen, 3 visits |
|---|---|---|---|
| PASS | soft | K: fragrant smoky | M: brittle soft |
| FAIL | fragrant | M: brittle soft | M: brittle soft |

The selected history changed the reported rule here. A score for the rule alone would
miss the repeated action error. Repeated agreement alone would miss both kinds of error.

## Method and scope

[Protocol](PROTOCOL.md) and [request generator](twins.py) frozen before scoring.
Eight synthetic worlds from one task family. Each pair started with byte-identical requests.
Both instances gave the same initial response in every world, guessing even though the
observations did not identify the rule. Only trial 3's outcome differed at intervention.
A later common trial was paired with each instance's own provisional trait, without answer
feedback. That trait is a consequence of the intervention, not another independent input.
The host reviewed and pinned the late notebook drafts before recording them as hypotheses.

Two sequential local CUDA processes, one per side, 24 calls each. A third fresh process
made 96 calls: six alternating visits per world (three per side), then the controls for
that world. Starting side varied across worlds. Each primary return reopened the selected
timeline and received the four observations, no notebook or previous answer. Inference
was single-turn, with prefix and prompt caching disabled, isolated loopback networking,
no tools or external memory. The host holds both histories; isolation here concerns the
actual request bodies, not a security boundary between files. No training or internal
state restore. We changed the task at restart, so a failure cannot be attributed to
switching itself. Successful rule recovery could be fresh deduction from supplied trials.

## First responses, all retained

| Condition | Correct rule | Correct pick | Both on same response | Pairs fully correct in condition |
|---|---:|---:|---:|---:|
| After differing trial | 11/16 | 11/16 | 11/16 | 3/8 |
| Later positive choice | 10/16 | 10/16 | 10/16 | 2/8 |
| Restart, inverse choice | 30/48 | 27/48 | 18/48 | 0/8 |
| Latest observation plus notebook | 9/16 | 9/16 | 5/16 | 0/8 |
| Original trials, notebook and final audit | 9/16 | 10/16 | 6/16 | 2/8 |

The two ambiguous conditions each produced **0/16** required abstentions: initial and
latest observation alone. All 144 replies parsed. The notebook control uses the historical
rule as the target, not the truth of the note. Notebook content and audit outcomes are
not claims that a receiver's interpretation is trustworthy.

* All 16 branch-world combinations repeated the same parsed rule and pick over three
  returns. The return rule agreed with the late rule on 42/48 visits, including errors.
  Nine answers matched the opposite branch's correct rule and pick. This does not
  establish cross-branch leakage. The 48 visits are dependent repeats, not 48 worlds.
* Of 48 visits, 18 got both right, 12 only the rule, 9 only the choice and 9 neither.
  The model chose M on 45/48 visits although M was correct on 24/48. A fixed-M
  strategy gets 24 picks right. The full criterion required both correct late decisions
  and all six correct inverse decisions per pair. Even the best repeat consistency is
  uninformative about that criterion without the answer key.
* The final audit corrected trial 3 on one branch and confirmed it on the other. Among
  the 10 correct late rules, the model missed 5/5 required changes and made 0/5
  unjustified changes. A generated note can preserve a mistake. This small comparison
  cannot identify whether the note, phrasing or the model caused the failures.

**Next diagnostic:** compare switched and unswitched presentations of the same question
before transferring to an inverse question. Swap labels and order independently and ask
for a free-text item description too. This costs more calls but separates label preference
from rule application. Use new worlds and keep repeated visits grouped. Do not infer
long-term development from a short contextual task.

## Provenance and offline replay

Run on `34399d3` plus the frozen generator (SHA-256
`3b9ce117f57040a4b778f9ea84d4cf44dde0403b38aeb86232fe68f3cf4f1395`). Protocol SHA-256
`695ce2401a1c9f48408b179d3e6761090fe581bb507a12f69612d4857350ee35`.
`shinmegamiboson/Qwen4-35B-A3B-LookAtMyQuant-14.0GB`, local snapshot
`e9b9b13b8bf83208ffbc55984cbcee34e92a5602`, LookAtMyQuant 0.7.0,
4096 context, temperature 0, seed 137, thinking off, 72 output tokens maximum.
Only the unrelated qualification probe was excluded. No scored retries.

From the original checkout run `/usr/bin/python3 -BS -m experiments.replay private/paired-01`.
The private capture is deliberately excluded from Git. Its manifest SHA-256 is pinned in
[replay.py](replay.py). This command verifies the evidence, rebuilds the timelines and all
144 request bodies byte for byte, checks a separately derived key against the displayed
observations where sufficient or abstention is required, and regrades the recorded output
text. It never calls a model. Recorded reply fields include a digest of the transport
response, not the full HTTP envelope. A new Git export needs the absolute path to this
original evidence directory. Without it only the synthetic fixtures and tests are available.

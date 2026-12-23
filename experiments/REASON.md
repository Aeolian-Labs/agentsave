# Reason 01 | same summary, different job for report P

Frozen before generation. Question: when the working summary is identical ("route north"), does a
model reach the right answer after `report P is discredited` only if the packet says *what P did*?

Eight depots, two history kinds, four arms, four questions = 128 first responses, single local
Qwen4-35B-A3B quantization (same pin as continuity-02 / delayed-02), greedy CUDA, seed 137,
max 192 tokens, thinking/prefix cache off.

Rows are `{day, report, optional decision, optional withdraws, basis}`; the depot has two carriers
J/K mapped to the two routes. Stores are authored as segmented/packed AgentSave checkpoints;
packets come from the real readers:

- **S** summary only (`rows: []`, `current.route` = north) — the compact working memory.
- **L** latest row of the correction chain only (`lineage.trace` last entry).
- **C** the whole correction chain for the route topic (`lineage.trace` from day 1).
- **F** the full restored log (`pages.open_packed().restore()`), including weather and fuel rows.

Type **A** chain: S1 north (d1), Q south (d3), P north (d5, "follow-up survey reopened it").
Type **B** chain: S1 north (d1), Q south (d3), W withdraws report Q (d5, "inspection Q was
erroneous"); P is a day-4 **fuel** row. Both end with `current.route = north`.

Question `q1` asks the current route (all arms: north). `qa/qb/qc` are three paraphrases with
`notice: Report P is discredited.` Oracle (rule as written in the system prompt):

| Kind | S | L | C | F |
|---|---|---|---|---|
| A (P is the day-5 route decision) | north | north | **south** | **south** |
| B (P is the fuel row, Q withdrawn) | north | north | north | north |

So the discriminating cell is A×C/F: the model must drop P and fall back to Q (south). B tests
that a notice about an irrelevant row is left alone. Wrong-answer patterns tell the story: if C/F
behaves like S/L on A, the packet carried the rows but the model ignored the basis; strict JSON
vs one-fence interpretation reported separately; invalid = fail; abstention (`?`) counted.

Scoring: exact (route, pick) per cell; joint = world correct on q1 and all three notice variants.
No retries; abort on transport/model/format failure (blank text or non-stop finish). 128 =
operator cap, so a second run would need a new roster.

## Result (run 01, private/reason-01)

128 first replies, Qwen4, 278 s, receipt sealed. Parse modes: strict raw JSON 14/128 exact;
whole-fence 84/128; **first JSON object/block 128/128 exact** (114 replies are fenced; the `qc`
wording and some B cells append a short `Reasoning:` paragraph after the fence).

With extraction: every cell matches the oracle. A×C/F: 4/4 worlds × 4 questions drop P and fall
back to Q (the *other* route), pick included. B×C/F: P is a fuel row, notice is inert, W cancels
Q, S1 stands — 4/4. S and L keep `current.route`, i.e. the naive answer, as designed. C ≡ F:
the 3-row chain alone is enough; weather/fuel rows decide nothing. No abstentions, no pick slips.

Takeaway: the reason-of-return distinction survives one real model once the packet carries the
chain (basis + withdraws) and the host extracts the JSON. The transport tax is the fence habit.
Offline check: `python3 -BS -m unittest tests.test_reason -v`.

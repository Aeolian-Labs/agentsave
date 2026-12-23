# Adaptive question protocol

Development is the complete 0058 10-day single-flip set, **including** the 90
post hoc misses. Freeze here before scoring anything new. Keep the DD index and
first LL successor, then the same 32 successor questions (all pairs, skip 0..7).
For each original paired with every allowed changed version count surviving
substitutions after both familiar tests and the 32 questions. Use all 12-day
histories with single flips in days 1..11 and, separately, two distinct flips in
that range. Include day 12 in every answer. A second fresh length (14) tests
whether a fixed-size panel still suffices as the unqueried suffix grows.

On residual pairs ask up to four additional questions: did positions i and j
agree? Compare the fixed first pair and a fixed four (day 1 vs days 2..5),
a panel learned greedily on 12-day single flips then frozen for the others,
and an adaptive rule which refits to the still indistinguishable pairs each step.
Maximize newly distinguished pairs; tie-break lexicographically by day numbers.
The adaptive rule knows the **set** of competing histories, not which is true.
Report counts after each question, stop when no gains remain. In-sample gains
are diagnostic coverage, not held-out prediction. Count directed offers; symmetric
pairs are not independent. A change back to identical active values cannot be
separated at all by this question family. Do not use any answer as authority.

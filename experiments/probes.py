"""Which questions separate competing histories? See PROBES.md for the split."""

import json
from itertools import combinations


def _panel(s):
    idx = tuple((j, s[j + 2]) for j in range(len(s) - 2) if s.startswith("DD", j))

    def after(pair, start):
        j = s.find(pair, start, len(s) - 1)
        return "-" if j < 0 else s[j + 2]

    return (
        (idx, after("LL", 0)),
        tuple(after(q, j) for j in range(8) for q in ("DD", "DL", "LD", "LL")),
    )


def _miss(pair, i, j):
    a, b = pair
    return (a[i] == a[j]) == (b[i] == b[j])


def adapt(pairs, length, budget):
    chosen = []
    remaining = pairs
    for _ in range(budget):
        if not remaining:
            break
        count, i, j = min(
            (sum(_miss(p, i, j) for p in remaining), i, j)
            for i, j in combinations(range(length), 2)
        )
        if count == len(remaining):
            break
        chosen.append([i + 1, j + 1, len(remaining) - count])
        remaining = [p for p in remaining if _miss(p, i, j)]
    return chosen, len(remaining)


def run(length, kind, panel_size=32, transfer=()):
    if (
        length not in (10, 12, 14)
        or kind not in ("single", "double")
        or panel_size != 32
    ):
        raise ValueError("outside protocol")
    strings = [
        format(n, f"0{length}b").replace("0", "D").replace("1", "L")
        for n in range(1 << length)
    ]
    views = [_panel(s) for s in strings]
    masks = [
        sum(1 << n for n in ns)
        for ns in combinations(range(1, length), 1 if kind == "single" else 2)
    ]
    familiar = 0
    residual = []
    for n, (old, answers) in enumerate(views):
        for mask in masks:
            m = n ^ mask
            if old == views[m][0]:
                familiar += 1
                if answers == views[m][1]:
                    residual.append((strings[n], strings[m]))

    def left(panel):
        return sum(
            all(_miss(pair, i - 1, j - 1) for i, j in panel) for pair in residual
        )

    greedy, count = adapt(residual, length, 4)
    return {
        "days": length,
        "kind": kind,
        "pairs": len(masks) * len(strings),
        "familiar": familiar,
        "residual": len(residual),
        "first": left([(1, 2)]),
        "fixed": left([(1, j) for j in range(2, 6)]),
        "transfer": left(transfer) if transfer else None,
        "greedy": greedy,
        "remaining": count,
    }


def compare():
    dev = run(10, "single")
    fit = run(12, "single")
    frozen = tuple((i, j) for i, j, _ in fit["greedy"])
    return [dev, fit] + [
        run(n, k, transfer=frozen)
        for n, k in ((12, "double"), (14, "single"), (14, "double"))
    ]


if __name__ == "__main__":
    print(json.dumps(compare(), sort_keys=True))

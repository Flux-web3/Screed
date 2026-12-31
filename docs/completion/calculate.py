"""How much of SCREED is done, from ``inventory.tsv``: ``python docs/completion/calculate.py``.

A requirement weighs importance (1-5) times complexity (1-3). Percentages are judgements
against the evidence in ``../COMPLETION.md``; "seen" needs an observation in production.
Overall = 55% built + 15% tested + 15% released + 15% seen in production.
"""

from collections import defaultdict
from pathlib import Path

PARTS = {"built": 0.55, "tested": 0.15, "released": 0.15, "seen": 0.15}
NAMES = {
    "D": "1. Core job discovery and intelligence",
    "C": "2. Job and career management",
    "U": "3. User experience and platforms",
    "I": "4. Infrastructure, automation and reliability",
    "S": "5. Security and production readiness",
}


def main() -> None:
    totals: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for line in Path(__file__).with_name("inventory.tsv").read_text("utf-8").splitlines():
        if line.startswith("#"):
            continue
        key, importance, complexity, *shares = line.split("\t")[:7]
        weight = int(importance) * int(complexity)
        for group in (key[0], "all"):
            totals[group]["items"] += 1
            totals[group]["weight"] += weight
            for name, share in zip(PARTS, shares, strict=True):
                totals[group][name] += weight * int(share)
    print(
        "| Workstream | Items | Weight | Built | Tested | Released | Seen in production | Overall |"
    )
    print("|---|---|---|---|---|---|---|---|")
    for group in (*NAMES, "all"):
        t = totals[group]
        shares = {name: t[name] / t["weight"] for name in PARTS}
        overall = sum(shares[name] * part for name, part in PARTS.items())
        cells = [f"{t['items']:.0f}", f"{t['weight']:.0f}", *(f"{s:.0f}%" for s in shares.values())]
        print(f"| {NAMES.get(group, 'All')} | {' | '.join(cells)} | {overall:.0f}% |")


if __name__ == "__main__":
    main()

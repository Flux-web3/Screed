"""Measure how well the title rules place labelled job titles.

    python scripts/evaluate_classification.py [labels.tsv] [--errors]

Reads files only: no database, no network. A line of the label file is
``region, title, seniority the source stated, functions, seniority``. A function or
level cell is ``-`` (the title shows none in our vocabulary), ``?`` (people would
disagree: not scored), alternatives separated by ``,`` (any is right), or functions
joined by ``+`` (the job is both; naming one of them is right). The level ``!`` means
that the title shows none and the source's label is wrong for it.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter

from screed_api.intelligence import CLASSIFIER_VERSION, EnrichmentInput, enrich

LABELS = Path(__file__).resolve().parents[1] / "tests/data/classification_titles.tsv"


def rows(path: Path) -> list[list[str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.split("\t") for line in lines if line and not line.startswith("# ")]


def measure(data: list[list[str]]) -> dict[str, dict[str, object]]:
    """Per field: counts, accuracy, precision, recall and the wrong answers."""
    out: dict[str, dict[str, object]] = {}
    for field, column in (("job_function", 3), ("seniority", 4)):
        count: Counter[str] = Counter()
        errors: list[tuple[str, str, str, str]] = []
        for row in data:
            if row[column] == "?":
                continue
            job = enrich(EnrichmentInput(title=row[1], source_seniority=row[2] or None))
            got = getattr(job, field)
            if field == "seniority" and row[column] == "-" and got and row[2]:
                # The title says nothing; the source does. Neither right nor wrong here.
                count["source_only"] += 1
                continue
            want = set() if row[column] in ("-", "!") else set(re.split("[,+]", row[column]))
            kind = (
                ("right" if got in want else "wrong" if want else "invented")
                if got
                else ("missed" if want else "rightly_unknown")
            )
            count[kind] += 1
            if kind in ("wrong", "invented", "missed"):
                errors.append((kind, row[1], str(got), row[column]))
        answered = count["right"] + count["wrong"] + count["invented"]
        labelled = count["right"] + count["wrong"] + count["missed"]
        scored = answered + count["missed"] + count["rightly_unknown"]
        out[field] = {
            **count,
            "scored": scored,
            "accuracy": round((count["right"] + count["rightly_unknown"]) / scored, 3),
            "precision": round(count["right"] / answered, 3) if answered else None,
            "recall": round(count["right"] / labelled, 3) if labelled else None,
            "unknown_rate": round((count["missed"] + count["rightly_unknown"]) / scored, 3),
            "errors": errors,
        }
    return out


def main() -> None:
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    data = rows(Path(arguments[0]) if arguments else LABELS)
    print(f"{CLASSIFIER_VERSION}: {len(data)} titles")
    for region in ("all", *sorted({row[0] for row in data})):
        chosen = data if region == "all" else [row for row in data if row[0] == region]
        for field, result in measure(chosen).items():
            errors = result.pop("errors")
            print(f"{region:4}{field:13}", " ".join(f"{k}={v}" for k, v in result.items()))
            if region == "all" and "--errors" in sys.argv:
                for error in errors:  # type: ignore[attr-defined]
                    print("    ", " | ".join(error))
    start = perf_counter()
    for row in data:
        enrich(EnrichmentInput(title=row[1], source_seniority=row[2] or None))
    print(f"{(perf_counter() - start) / len(data) * 1e6:.0f} microseconds a title")


if __name__ == "__main__":
    main()

"""Build data/dish_aliases.csv (loaded by the seed) from the LLM alias draft.

- Draft rows with no flag in ``notes`` (and keep != no) -> source "llm_generated": imported
  without a human review, so the paper can say so.
- Flagged rows -> data/review/dish_aliases_flagged.csv for the user. Rows marked
  keep = yes there are imported with source "reviewed_csv"; keep = no or empty are not.

Run from backend/: python scripts/build_dish_aliases.py
"""

from __future__ import annotations

import csv
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
DRAFT = DATA / "review" / "dish_aliases_draft.csv"
FLAGGED = DATA / "review" / "dish_aliases_flagged.csv"
OUT = DATA / "dish_aliases.csv"
KEEP = "keep (yes/no)"


def _read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    draft = _read(DRAFT)
    previous = {}
    if FLAGGED.exists():  # keep the user's answers when rebuilding
        previous = {(r["dish_name"], r["country"], r["alias"]): r[KEEP] for r in _read(FLAGGED)}
    out, flagged = [], []
    for r in draft:
        keep = r[KEEP].strip().lower()
        if keep == "no":
            continue
        row = {k: r[k] for k in ("dish_name", "country", "alias", "language")}
        if not r["notes"].strip():
            out.append(row | {"source": "llm_generated"})
            continue
        answer = previous.get((r["dish_name"], r["country"], r["alias"]), r[KEEP]).strip()
        flagged.append(row | {"notes": r["notes"], KEEP: answer})
        if answer.lower() == "yes":
            out.append(row | {"source": "reviewed_csv"})
    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["dish_name", "country", "alias", "language", "source"])
        w.writeheader()
        w.writerows(out)
    with FLAGGED.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["dish_name", "country", "alias", "language", "notes", KEEP])
        w.writeheader()
        w.writerows(flagged)
    print(f"{OUT.name}: {len(out)} aliases; {FLAGGED.name}: {len(flagged)} flagged rows")


if __name__ == "__main__":
    main()

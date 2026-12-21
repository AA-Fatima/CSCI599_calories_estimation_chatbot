"""Synthetic meal labels: a PIPELINE CHECK ONLY, never a paper number.

    python -m app.meals.synthetic      # writes data/meals/synthetic_meal_labels.csv

Made-up users with made-up habits (fixed seed), so the classifier, the features and the
evaluation can be built and tested before real labels exist. Every row has
source = "synthetic". The patterns (foods per meal, hours, skipped meals) are Claude's
assumptions for a Lebanese user, so a model scores well on them by construction: the
numbers say the code works, not that meal detection works for real people.
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data" / "meals"
OUT = DATA / "synthetic_meal_labels.csv"
SEED = 42
COUNTRY = "Lebanon"  # the synthetic users' country: a data choice, not a code default
FIELDS = ["user_id", "day", "weekday", "local_hour", "kcal", "food_text", "country", "label",
          "source"]  # fmt: skip

# (food, kcal low, kcal high); some foods appear in two meals on purpose.
FOODS = {
    "breakfast": [
        ("man2oushe zaatar", 300, 450), ("man2oushe jebne", 350, 520), ("labneh w khebez", 250, 400),
        ("foul", 300, 450), ("fatteh", 400, 600), ("ka3ke", 250, 380), ("bayd w khebez", 300, 450),
        ("ahwe", 5, 60),
    ],
    "lunch": [
        ("kebbe bel saynieh", 500, 800), ("mjadra", 450, 700), ("riz w djej", 550, 850),
        ("mloukhieh w riz", 500, 800), ("fasolia w riz", 500, 750), ("kousa mehshi", 400, 650),
        ("warak enab", 350, 600), ("shish barak", 550, 850), ("bamia w riz", 450, 700),
        ("fattoush", 150, 300),
    ],
    "dinner": [
        ("shawarma djej", 500, 900), ("tawook sandwich", 450, 700), ("fattoush", 150, 300),
        ("tabbouleh", 150, 300), ("labneh w khebez", 250, 400), ("man2oushe zaatar", 300, 450),
        ("burger", 550, 900), ("pizza", 600, 1000), ("salata", 100, 250),
    ],
    "snack": [
        ("tfeha", 60, 100), ("mouz", 80, 120), ("chocolate", 150, 300), ("nuts", 150, 300),
        ("ka3ke", 250, 380), ("ahwe", 5, 60), ("maamoul", 120, 250), ("knefe", 350, 550),
    ],
}  # fmt: skip


def generate(users: int = 30, days: int = 28, seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for u in range(users):
        uid = f"synthetic-{u:03d}"
        usual = {"breakfast": rng.uniform(6.5, 9.5), "lunch": rng.uniform(13, 15.5),
                 "dinner": rng.uniform(19.5, 22)}  # fmt: skip
        skip = {"breakfast": rng.uniform(0.1, 0.5), "lunch": 0.05, "dinner": rng.uniform(0.05, 0.3)}
        for d in range(days):
            weekday = d % 7
            weekend = weekday in (5, 6)
            meals = [m for m in ("breakfast", "lunch", "dinner") if rng.random() >= skip[m]]
            events = []
            for m in meals:
                shift = {"breakfast": 1.5, "lunch": 0.5, "dinner": 0.3}[m] if weekend else 0.0
                events.append((m, rng.gauss(usual[m] + shift, 0.7)))
            for _ in range(rng.choice((0, 0, 1, 1, 2))):
                events.append(("snack", rng.uniform(10, 23.5)))
            for meal, hour in events:
                n = 1 if meal == "snack" else rng.choice((1, 1, 2))
                picks = rng.sample(FOODS[meal], n)
                rows.append({
                    "user_id": uid, "day": d, "weekday": weekday,
                    "local_hour": round(min(max(hour, 0.0), 23.99), 2),
                    "kcal": sum(rng.randint(lo, hi) for _, lo, hi in picks),
                    "food_text": "; ".join(f for f, _, _ in picks),
                    "country": COUNTRY, "label": meal, "source": "synthetic",
                })  # fmt: skip
    return rows


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    rows = generate()
    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} synthetic rows -> {OUT}")


if __name__ == "__main__":
    main()

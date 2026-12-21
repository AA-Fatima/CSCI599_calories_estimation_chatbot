"""Meal detection: time-only rule vs Logistic Regression, split by user.

    python -m app.meals.evaluate                       # synthetic set, 5 folds
    python -m app.meals.evaluate --with-user-labels    # + real corrections from meal_labels
    python -m app.meals.evaluate --save data/models/meal_lr.joblib   # fit on all, save

GroupKFold by user: no user is in both train and test. Personal habits for a test user
come only from that user's EARLIER days (as in real use: the app learns a new user's
times as they label meals). Metrics: accuracy and macro-F1, mean and std over folds,
appended to data/eval/results/meal_detection.csv with the data used.

On the synthetic set (the default) the result is a PIPELINE CHECK ONLY, never a paper
number: the data was made with the very patterns the models learn (app/meals/synthetic.py).
"""

from __future__ import annotations

import argparse
import csv
import os
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import GroupKFold

from app.meals.model import LogRegMeal, MealExample, TimeRule, habits_of, predict
from app.meals.synthetic import OUT as SYNTHETIC_PATH
from app.meals.windows import MEALS

RESULTS = Path(__file__).resolve().parents[2] / "data" / "eval" / "results"
CSV_PATH = RESULTS / "meal_detection.csv"
FIELDS = ["run", "date", "git_commit", "data", "note", "rows", "users", "folds", "seed",
          "model", "accuracy", "accuracy_std", "macro_f1", "macro_f1_std"]  # fmt: skip
SEED = 0


def load_csv(path: Path = SYNTHETIC_PATH) -> tuple[list[MealExample], list[str], list[int]]:
    xs, ys, days = [], [], []
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            xs.append(MealExample(float(r["local_hour"]), int(r["weekday"]), float(r["kcal"]),
                                  r["food_text"], r["country"], r["user_id"]))  # fmt: skip
            ys.append(r["label"])
            days.append(int(r["day"]))
    return xs, ys, days


async def load_user_labels() -> tuple[list[MealExample], list[str], list[int]]:
    """Real labels (user choices and corrections) from the meal_labels table."""
    from sqlalchemy import select

    from app.database import AsyncSessionLocal, engine
    from app.models.database import MealLabel

    try:
        async with AsyncSessionLocal() as db:
            rows = (await db.scalars(select(MealLabel).where(MealLabel.source == "user"))).all()
    finally:
        await engine.dispose()
    xs = [MealExample(r.local_hour, r.weekday, r.kcal, r.food_text, r.country,
                      str(r.user_id) if r.user_id else f"label-{r.id}") for r in rows]  # fmt: skip
    return xs, [r.label for r in rows], [r.local_date.toordinal() for r in rows]


def _earlier_habits(xs, ys, days, idx: list[int]):
    """For each test example, its user's habits from labeled examples on earlier days."""
    out = []
    for i in idx:
        prev = [j for j in idx if xs[j].user_id == xs[i].user_id and days[j] < days[i]]
        h = habits_of([xs[j] for j in prev], [ys[j] for j in prev])
        out.append(h.get(xs[i].user_id))
    return out


def cross_validate(xs, ys, days, folds: int = 5, seed: int = SEED) -> dict[str, dict]:
    groups = [x.user_id for x in xs]
    models = {
        "time_rule": lambda: TimeRule(),
        "logreg": lambda: LogRegMeal(personal=False, seed=seed),
        "logreg_personal": lambda: LogRegMeal(personal=True, seed=seed),
    }
    scores = {name: {"accuracy": [], "macro_f1": []} for name in models}
    for train, test in GroupKFold(n_splits=folds).split(xs, ys, groups):
        train, test = list(train), list(test)
        habits = _earlier_habits(xs, ys, days, test)
        truth = [ys[i] for i in test]
        for name, make in models.items():
            m = make().fit([xs[i] for i in train], [ys[i] for i in train])
            pred = [p for p, _ in predict(m, [xs[i] for i in test],
                                          habits if name == "logreg_personal" else None)]  # fmt: skip
            scores[name]["accuracy"].append(accuracy_score(truth, pred))
            scores[name]["macro_f1"].append(
                f1_score(truth, pred, labels=list(MEALS), average="macro", zero_division=0)
            )
    return {
        name: {k: (float(np.mean(v)), float(np.std(v))) for k, v in s.items()}
        for name, s in scores.items()
    }


def main() -> None:
    import asyncio

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--with-user-labels", action="store_true")
    ap.add_argument("--no-synthetic", action="store_true", help="real user labels only")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--save", help="fit logreg_personal on all the data and save it here")
    args = ap.parse_args()

    xs, ys, days = ([], [], []) if args.no_synthetic else load_csv()
    data = [] if args.no_synthetic else ["synthetic"]
    if args.with_user_labels or args.no_synthetic:
        ux, uy, ud = asyncio.run(load_user_labels())
        xs, ys, days = xs + ux, ys + uy, days + ud
        data.append(f"user({len(ux)})")
    users = len({x.user_id for x in xs})
    if users < args.folds:
        raise SystemExit(f"{users} users: need at least {args.folds} for {args.folds} folds")

    results = cross_validate(xs, ys, days, args.folds)
    synthetic_only = data == ["synthetic"]
    now = datetime.now(UTC)
    RESULTS.mkdir(parents=True, exist_ok=True)
    new = not CSV_PATH.exists()
    with CSV_PATH.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        for name, r in results.items():
            w.writerow({
                "run": f"{now:%Y-%m-%d_%H%M%S}_meals", "date": now.isoformat(timespec="seconds"),
                "git_commit": os.environ.get("GIT_COMMIT", "unknown"), "data": "+".join(data),
                "note": "pipeline check only, not a paper number" if synthetic_only else "",
                "rows": len(xs), "users": users, "folds": args.folds, "seed": SEED,
                "model": name,
                "accuracy": round(r["accuracy"][0], 4), "accuracy_std": round(r["accuracy"][1], 4),
                "macro_f1": round(r["macro_f1"][0], 4), "macro_f1_std": round(r["macro_f1"][1], 4),
            })  # fmt: skip
            print(f"{name:16s} acc {r['accuracy'][0]:.3f} ± {r['accuracy'][1]:.3f}   "
                  f"macro-F1 {r['macro_f1'][0]:.3f} ± {r['macro_f1'][1]:.3f}")  # fmt: skip
    if args.save:
        import joblib

        out = Path(args.save)
        out.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(LogRegMeal(personal=True, seed=SEED).fit(xs, ys), out)
        print(f"saved logreg_personal ({'+'.join(data)}) -> {out}")


if __name__ == "__main__":
    main()

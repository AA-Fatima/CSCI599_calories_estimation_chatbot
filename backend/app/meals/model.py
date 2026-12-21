"""Meal classifiers behind one interface: ``fit(examples, labels)`` / ``predict_proba``.

- ``TimeRule``: the baseline, the meal whose window (data/meal_windows.csv, the user's
  country or "*") holds the local hour, else snack.
- ``LogRegMeal``: scikit-learn Logistic Regression on
  * TF-IDF character 2-4-grams of the normalized food names (Arabizi spelling variants
    share n-grams: "man2oushe" / "mana2ish"),
  * hour as sin / cos (23:00 is next to 00:00), log kcal, weekend flag (data file),
  * with ``personal=True``, the user's usual hour for each meal: for each meal, whether
    the user has a habit and cos(2*pi*(hour - usual)/24). Habits come from the user's
    other labeled examples (leave-one-out while training, so an example never sees its
    own label).

Fixed random seed; models are plain objects that joblib can save.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from app.matching.normalize import normalize
from app.meals.windows import MEALS, meal_by_time, weekend_for

MIN_HABIT = 2  # labeled examples of a meal before its usual hour counts


@dataclass(frozen=True)
class MealExample:
    local_hour: float  # 0 <= h < 24, the user's local time
    weekday: int  # 0 = Monday
    kcal: float
    food_text: str  # the foods' names, e.g. "man2oushe zaatar; shai"
    country: str | None = None
    user_id: str | None = None


# meal -> (sum of sin, sum of cos, count) of the user's labeled hours
Habits = dict[str, tuple[float, float, int]]


def _angle(hour: float) -> float:
    return 2 * math.pi * hour / 24


def habits_of(examples: list[MealExample], labels: list[str]) -> dict[str | None, Habits]:
    """Per user, the circular sums of the hours of each labeled meal."""
    out: dict[str | None, dict[str, list[float]]] = defaultdict(
        lambda: {m: [0.0, 0.0, 0] for m in MEALS}
    )
    for x, y in zip(examples, labels, strict=True):
        s = out[x.user_id][y]
        s[0] += math.sin(_angle(x.local_hour))
        s[1] += math.cos(_angle(x.local_hour))
        s[2] += 1
    return {u: {m: tuple(v) for m, v in h.items()} for u, h in out.items()}


def _without(h: Habits, x: MealExample, y: str) -> Habits:
    """``h`` minus the example itself (leave-one-out)."""
    s, c, n = h[y]
    return {**h, y: (s - math.sin(_angle(x.local_hour)), c - math.cos(_angle(x.local_hour)), n - 1)}


def _habit_features(hour: float, h: Habits | None) -> list[float]:
    out = []
    for m in MEALS:
        s, c, n = h[m] if h else (0.0, 0.0, 0)
        if n >= MIN_HABIT and (s or c):
            usual = math.atan2(s, c)
            out += [1.0, math.cos(_angle(hour) - usual)]
        else:
            out += [0.0, 0.0]
    return out


class MealModel(Protocol):
    name: str

    def fit(self, examples: list[MealExample], labels: list[str]) -> MealModel: ...

    def predict_proba(
        self, examples: list[MealExample], habits: list[Habits | None] | None = None
    ) -> list[dict[str, float]]: ...


def predict(
    model: MealModel, examples: list[MealExample], habits: list[Habits | None] | None = None
) -> list[tuple[str, float]]:
    """(meal, probability) of the most likely meal for each example."""
    return [max(p.items(), key=lambda kv: kv[1]) for p in model.predict_proba(examples, habits)]


class TimeRule:
    name = "time_rule"

    def fit(self, examples, labels) -> TimeRule:
        return self

    def predict_proba(self, examples, habits=None) -> list[dict[str, float]]:
        return [
            {m: float(m == meal_by_time(x.local_hour, x.country)) for m in MEALS} for x in examples
        ]


class LogRegMeal:
    def __init__(self, personal: bool = True, c: float = 1.0, seed: int = 0):
        self.personal = personal
        self.c = c
        self.seed = seed
        self.name = "logreg_personal" if personal else "logreg"

    def _numeric(self, examples, habits) -> np.ndarray:
        rows = []
        for x, h in zip(examples, habits, strict=True):
            a = _angle(x.local_hour)
            row = [math.sin(a), math.cos(a), math.log1p(max(x.kcal, 0.0)),
                   float(x.weekday in weekend_for(x.country))]  # fmt: skip
            if self.personal:
                row += _habit_features(x.local_hour, h)
            rows.append(row)
        return np.array(rows, dtype=float)

    def _matrix(self, examples, habits, fit: bool):
        texts = [normalize(x.food_text) for x in examples]
        num = self._numeric(examples, habits)
        if fit:
            self.vectorizer = TfidfVectorizer(
                analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True
            ).fit(texts)
            self.scaler = StandardScaler().fit(num)
        return hstack(
            [self.vectorizer.transform(texts), csr_matrix(self.scaler.transform(num))]
        ).tocsr()

    def fit(self, examples: list[MealExample], labels: list[str]) -> LogRegMeal:
        by_user = habits_of(examples, labels) if self.personal else {}
        habits = [
            _without(by_user[x.user_id], x, y) if self.personal and x.user_id else None
            for x, y in zip(examples, labels, strict=True)
        ]
        X = self._matrix(examples, habits, fit=True)
        # alpha = 1 / C (scikit-learn >= 1.10 renamed the regularization parameter)
        self.clf = LogisticRegression(max_iter=2000, alpha=1.0 / self.c, random_state=self.seed)
        self.clf.fit(X, labels)
        return self

    def predict_proba(self, examples, habits=None) -> list[dict[str, float]]:
        habits = habits if habits is not None else [None] * len(examples)
        probs = self.clf.predict_proba(self._matrix(examples, habits, fit=False))
        classes = list(self.clf.classes_)
        return [
            {m: float(p[classes.index(m)]) if m in classes else 0.0 for m in MEALS} for p in probs
        ]

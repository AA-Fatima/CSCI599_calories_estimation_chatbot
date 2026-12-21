"""Which meal an entry is, in this order:

1. the user chose it (always wins; saved as a label);
2. a meal word in the message ("t3ashet ...", "for lunch") -> keyword;
3. the meal the parse step read from the message (ChatResponse.meal) -> parse;
4. the classifier, if one is configured (MEAL_MODEL_PATH) -> model, with its probability;
   below CONFIRM_BELOW the client should ask, and the answer becomes a label;
5. the time-only rule (data/meal_windows.csv) -> time_rule.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from loguru import logger

from app.config import settings
from app.meals.keywords import meal_from_text
from app.meals.model import Habits, MealExample, MealModel, predict
from app.meals.windows import meal_by_time

CONFIRM_BELOW = 0.6


@dataclass(frozen=True)
class MealDecision:
    meal: str
    source: str  # user | keyword | parse | model | time_rule
    confidence: float | None = None  # model probability; None for rules


def needs_confirmation(source: str | None, confidence: float | None) -> bool:
    return source == "model" and confidence is not None and confidence < CONFIRM_BELOW


@lru_cache
def load_model(path: str) -> MealModel | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_absolute():
        p = Path(__file__).resolve().parents[2] / p
    if not p.exists():
        logger.warning(f"meal model {p} not found: using the time rule")
        return None
    import joblib

    return joblib.load(p)


def decide(
    example: MealExample,
    message: str | None = None,
    user_meal: str | None = None,
    parsed_meal: str | None = None,
    model: MealModel | None = None,
    habits: Habits | None = None,
) -> MealDecision:
    if user_meal:
        return MealDecision(user_meal, "user")
    if kw := meal_from_text(message):
        return MealDecision(kw, "keyword")
    if parsed_meal:
        return MealDecision(parsed_meal, "parse")
    model = model if model is not None else load_model(settings.meal_model_path)
    if model is not None:
        meal, p = predict(model, [example], [habits])[0]
        return MealDecision(meal, "model", round(p, 3))
    return MealDecision(meal_by_time(example.local_hour, example.country), "time_rule")

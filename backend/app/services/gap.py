"""The day's gap: targets minus what was eaten, per macro and per meal (pure, no database).

- ``remaining = target - eaten`` for kcal and each macro (negative = over).
- A meal (breakfast / lunch / dinner) is "missing" only once its window has ended
  (data/meal_windows.csv, the user's country or "*"); before that it is "pending".
  A logged meal far below its expected share (share x the day's kcal target) is "small",
  also only after its window. Snacks have no window and are never missing.
- Excess: eaten kcal above the target by more than the tolerance. Then no food is
  suggested that day, and an optional activity is offered: kcal = MET x kg x hours.
- The day is "final" once it is over in the user's time zone; before that it is
  "in_progress" and nothing is called under target.

The wording is left neutral on purpose (no guilt): codes for the client, short notes.
Thresholds (Claude's defaults, 21 Dec 2026; see NEEDS_REVIEW.md):
- TOLERANCE 10%: on target within +/-10% of the kcal target.
- SMALL_MEAL 50%: a meal below half its expected share is "small".
- Activity: brisk walking, 3.5 MET (Ainsworth et al., 2011 Compendium of Physical
  Activities, code 17200: walking 2.8-3.2 mph, level, moderate pace), capped at 60 min.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from app.meals.windows import Window

TOLERANCE = 0.10
SMALL_MEAL = 0.50
WALK_MET = 3.5
MAX_ACTIVITY_MIN = 60
MACROS = {"calories": "calories", "protein": "protein_g", "carbs": "carbs_g", "fat": "fat_g"}
WINDOWED = ("breakfast", "lunch", "dinner")


@dataclass
class MacroGap:
    target: float
    eaten: float
    remaining: float
    percent: float  # eaten / target x 100


@dataclass
class MealGap:
    meal: str
    status: str  # logged | small | pending | missing | none (snack)
    eaten_kcal: float
    expected_kcal: float
    window: tuple[float, float] | None


@dataclass
class Activity:
    name: str
    met: float
    minutes: int
    kcal: float  # what those minutes burn: MET x kg x hours


@dataclass
class DayGap:
    date: date
    state: str  # in_progress | final
    status: str  # in_progress | under | on_target | over
    macros: dict[str, MacroGap]
    meals: list[MealGap]
    excess: bool
    suggest_food: bool  # False when over target: no food suggestions that day
    activity: Activity | None = None
    notes: list[str] = field(default_factory=list)


def _sum(entries, key: str, meal: str | None = None) -> float:
    return round(sum(e[key] for e in entries if meal is None or e["meal"] == meal), 1)


def compute_gap(
    day: date,
    now_local: datetime,
    targets: dict[str, float],
    entries: list[dict],
    windows: dict[str, Window],
    weight_kg: float | None = None,
) -> DayGap:
    """``targets``: calories, protein_g, carbs_g, fat_g. ``entries``: dicts with meal,
    calories, protein, carbs, fat. ``now_local``: the current time in the user's zone."""
    today = now_local.date()
    if day > today:
        raise ValueError("the day has not started yet")
    final = day < today
    hour = 24.0 if final else now_local.hour + now_local.minute / 60

    macros = {}
    for key, tkey in MACROS.items():
        target, eaten = targets[tkey], _sum(entries, key)
        macros[key] = MacroGap(target, eaten, round(target - eaten, 1),
                               round(100 * eaten / target, 1) if target else 0.0)  # fmt: skip
    kcal = macros["calories"]
    excess = kcal.eaten > kcal.target * (1 + TOLERANCE)
    if excess:
        status = "over"
    elif not final:
        status = "in_progress"
    elif kcal.eaten < kcal.target * (1 - TOLERANCE):
        status = "under"
    else:
        status = "on_target"

    meals, notes = [], []
    for name, w in windows.items():
        eaten = _sum(entries, "calories", name)
        expected = round(w.share * kcal.target, 1)
        logged = any(e["meal"] == name for e in entries)
        ended = name in WINDOWED and w.end is not None and hour >= w.end
        if name not in WINDOWED:
            st = "none" if not logged else "logged"
        elif not logged:
            st = "missing" if ended else "pending"
        elif ended and eaten < SMALL_MEAL * expected:
            st = "small"
        else:
            st = "logged"
        meals.append(MealGap(name, st, eaten, expected,
                             (w.start, w.end) if w.start is not None else None))  # fmt: skip
        if st == "missing":
            notes.append(f"No {name} logged.")
        elif st == "small":
            notes.append(f"{name.capitalize()} was lighter than usual for this time of day.")

    activity = None
    if excess:
        over = kcal.eaten - kcal.target
        notes.append(f"About {over:.0f} kcal above today's target. Tomorrow is a new day.")
        if weight_kg:
            per_min = WALK_MET * weight_kg / 60
            minutes = min(MAX_ACTIVITY_MIN, max(5, round(over / per_min / 5) * 5))
            activity = Activity("brisk walking", WALK_MET, minutes,
                                round(per_min * minutes))  # fmt: skip
    return DayGap(day, "final" if final else "in_progress", status, macros, meals, excess,
                  suggest_food=not excess, activity=activity, notes=notes)  # fmt: skip

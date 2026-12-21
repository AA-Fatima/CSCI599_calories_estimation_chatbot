"""Portion step (minimal version): turn the user's quantity + unit into servings / grams.

- Dish: no unit or a serving-like unit -> quantity servings; grams -> grams / dish weight;
  a unit in ``dish_portions`` -> its grams; any other unit counts as one serving per unit
  and the answer says it was assumed.
- USDA food: grams / kg / oz / lb directly, ml as grams (assumed); otherwise a matching
  ``usda_portions`` row (cup, tablespoon, large...); no unit -> the food's first USDA
  portion, or 100 g, both stated as assumptions.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.matching.normalize import normalize

_MASS = {"g": 1.0, "gram": 1.0, "grams": 1.0, "gr": 1.0, "kg": 1000.0, "kilo": 1000.0,
         "oz": 28.35, "ounce": 28.35, "lb": 453.6, "pound": 453.6}  # fmt: skip
_VOLUME_AS_GRAMS = {"ml": 1.0, "l": 1000.0, "liter": 1000.0, "litre": 1000.0}
_SERVING = {"serving", "portion", "plate", "dish", "meal", "sandwich", "wrap", "order"}
# words a USDA portion label may use for the same unit
_UNIT_WORDS = {
    "tablespoon": ("tablespoon", "tbsp"),
    "spoon": ("tablespoon", "tbsp"),
    "teaspoon": ("teaspoon", "tsp"),
    "cup": ("cup",),
    "bowl": ("cup",),
    "slice": ("slice",),
    "piece": ("piece", "medium", "large", "fruit", "item"),
    "loaf": ("pita", "loaf", "piece"),
    "small": ("small",),
    "medium": ("medium",),
    "large": ("large",),
}


_UNIT_SYNONYMS = {"tbsp": "tablespoon", "tbs": "tablespoon", "tsp": "teaspoon", "pc": "piece",
                  "pcs": "piece", "pieces": "piece"}  # fmt: skip
# USDA labels that mean "one whole item", preferred when the user gives a count only
_WHOLE = ("medium", "whole", "fruit", "item", "piece", "large", "egg")


def _unit(unit: str | None) -> str | None:
    u = normalize(unit or "")
    if not u:
        return None
    u = _UNIT_SYNONYMS.get(u, u)
    return u[:-1] if u.endswith("s") and u[:-1] in (_SERVING | set(_UNIT_WORDS)) else u


@dataclass
class Portion:
    servings: float | None = None  # dishes
    grams: float | None = None
    assumptions: list[str] = field(default_factory=list)


async def dish_portion(
    db: AsyncSession, dish_id: int, dish_weight: float, quantity: float | None, unit: str | None
) -> Portion:
    q = quantity if quantity and quantity > 0 else 1.0
    u = _unit(unit)
    if u is None or u in _SERVING:
        return Portion(servings=q, grams=q * dish_weight if dish_weight else None)
    if u in _MASS and dish_weight:
        grams = q * _MASS[u]
        return Portion(servings=grams / dish_weight, grams=grams)
    row = (
        await db.execute(
            text("SELECT grams FROM dish_portions WHERE dish_id = :d AND unit_norm = :u"),
            {"d": dish_id, "u": u},
        )
    ).first()
    if row and dish_weight:
        grams = q * row[0]
        return Portion(servings=grams / dish_weight, grams=grams)
    return Portion(
        servings=q,
        grams=q * dish_weight if dish_weight else None,
        assumptions=[f"no size for '{unit}' yet: counted 1 {unit} as 1 standard serving"],
    )


async def usda_portion(
    db: AsyncSession, fdc_id: int, quantity: float | None, unit: str | None
) -> Portion:
    q = quantity if quantity and quantity > 0 else 1.0
    u = _unit(unit)
    if u in _MASS:
        return Portion(grams=q * _MASS[u])
    if u in _VOLUME_AS_GRAMS:
        return Portion(grams=q * _VOLUME_AS_GRAMS[u], assumptions=[f"took {unit} as grams"])
    rows = (
        await db.execute(
            text(
                "SELECT amount, unit, modifier, description, gram_weight FROM usda_portions "
                "WHERE fdc_id = :f ORDER BY sequence NULLS LAST, id"
            ),
            {"f": fdc_id},
        )
    ).all()
    portions = []
    for amount, p_unit, modifier, desc, grams in rows:
        label = " ".join(x for x in (p_unit, modifier, desc) if x and x != "undetermined")
        portions.append((label, grams / (amount or 1.0)))
    if u is not None:
        words = _UNIT_WORDS.get(u, (u,))
        for label, g in portions:
            if any(w in normalize(label).split() for w in words):
                return Portion(grams=q * g)
        if portions:
            label, g = portions[0]
            return Portion(
                grams=q * g,
                assumptions=[f"no USDA size for '{unit}': used '{label}' ({g:g} g)"],
            )
        return Portion(grams=q * 100, assumptions=[f"no size for '{unit}': used 100 g"])
    if portions:
        whole = [p for p in portions if any(w in normalize(p[0]).split() for w in _WHOLE)]
        label, g = (whole or portions)[0]
        return Portion(grams=q * g, assumptions=[f"1 = {label} ({g:g} g)"])
    return Portion(grams=q * 100, assumptions=["no size known: counted 1 as 100 g"])

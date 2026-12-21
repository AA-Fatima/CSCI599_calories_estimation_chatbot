"""Portion step: turn the user's quantity + unit into servings / grams.

Dish (data/dish_portions.csv, loaded into dish_portions and unit_portions):
- no unit -> if the dish has a "piece" row, the number counts pieces ("2 fried kibbeh");
  otherwise it counts servings;
- a serving-like unit (plate, sandwich, serving...) -> servings;
- grams / kg -> grams / dish weight;
- the dish's own row for the unit (1 skewer of kafta), else a generic unit row (1 ladle,
  1 cup) -> grams / dish weight, and the answer states the size used;
- any other unit counts as one serving and the answer says it was assumed.

USDA food: grams / kg / oz / lb directly, ml as grams (assumed); otherwise a matching
``usda_portions`` row (cup, tablespoon, large...); no unit -> a whole-item USDA portion,
or 100 g, stated as assumptions.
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


# English abbreviations and Arabizi unit words (language, not country) -> one unit name
_UNIT_SYNONYMS = {
    "tbsp": "tablespoon", "tbs": "tablespoon", "tsp": "teaspoon", "pc": "piece",
    "pcs": "piece", "pieces": "piece", "skewers": "skewer", "loaves": "loaf",
    "kese": "cup", "kasse": "cup", "kafkir": "ladle", "ml3a": "tablespoon",
    "mal3a": "tablespoon", "rghif": "loaf", "sahen": "plate", "sa7en": "plate",
    "sikh": "skewer", "habbe": "piece", "7abbe": "piece", "2ot3a": "piece", "ot3a": "piece",
    "zabdiyye": "bowl",
}  # fmt: skip
# USDA labels that mean "one whole item", preferred when the user gives a count only
_WHOLE = ("medium", "whole", "fruit", "item", "piece", "large", "egg", "patty")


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


_OWN = "SELECT grams, source FROM dish_portions WHERE dish_id = :d AND unit_norm = :u"
_GENERIC = "SELECT grams, source FROM unit_portions WHERE unit_norm = :u"


async def _dish_unit_grams(
    db: AsyncSession, dish_id: int, u: str, own_only: bool = False
) -> tuple[float, str] | None:
    """Grams of one ``u`` for this dish: its own row first, then the generic unit."""
    sql = _OWN if own_only else f"({_OWN}) UNION ALL ({_GENERIC})"
    row = (await db.execute(text(sql + " LIMIT 1"), {"d": dish_id, "u": u})).first()
    return (row[0], row[1]) if row else None


def _size_note(n_unit: str, grams: float, source: str) -> str:
    est = " (estimated)" if source.lower().startswith("estimate") else ""
    return f"1 {n_unit} = {grams:g} g{est}"


async def dish_portion(
    db: AsyncSession, dish_id: int, dish_weight: float, quantity: float | None, unit: str | None
) -> Portion:
    q = quantity if quantity and quantity > 0 else 1.0
    u = _unit(unit)
    if u is None:
        # a bare number counts pieces only for dishes that have their own "piece" size
        piece = await _dish_unit_grams(db, dish_id, "piece", own_only=True) if quantity else None
        if piece and dish_weight:
            grams = q * piece[0]
            return Portion(grams / dish_weight, grams, [_size_note("piece", *piece)])
        return Portion(servings=q, grams=q * dish_weight if dish_weight else None)
    if u in _SERVING:
        return Portion(servings=q, grams=q * dish_weight if dish_weight else None)
    if u in _MASS and dish_weight:
        grams = q * _MASS[u]
        return Portion(servings=grams / dish_weight, grams=grams)
    size = await _dish_unit_grams(db, dish_id, u)
    if size and dish_weight:
        grams = q * size[0]
        return Portion(grams / dish_weight, grams, [_size_note(u, *size)])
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

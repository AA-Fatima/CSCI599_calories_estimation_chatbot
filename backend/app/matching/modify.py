"""Modify step: apply the user's changes ("bala toum", "extra cheese", "m3 batata") to the
linked dish's own ingredients.

Finding the ingredient a change is about, in order:
1. whole-word match of the target in the ingredient name ("salt" never matches
   "unsalted"); when several ingredients match, those whose first part of the USDA name
   (the head noun, "Peppers, sweet, red") matches win, so "pepper" means the bell pepper,
   not "Spices, pepper, black";
2. otherwise hybrid USDA retrieval on the target, kept only if one of the top hits is
   an ingredient of this dish (same fdc id).

Actions: remove -> ingredient dropped; extra -> + the amount given, else +50% (stated as
assumed); less -> - the amount given, else -50% (stated); add -> a target already in the
dish is treated as extra; otherwise the USDA top-1 for the target, with the amount given
or one default portion (stated). Every change is reported back in plain words.
"""

from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.matching.compute import usda_ingredient
from app.matching.link import retrieve_usda
from app.matching.normalize import normalize
from app.matching.portion import usda_portion
from app.matching.schemas import ParsedModification
from app.models.schemas import IngredientWithNutrition

EXTRA_DEFAULT = 0.5  # "extra X" with no amount = +50% of X
LESS_DEFAULT = 0.5  # "less X" with no amount = -50% of X
RETRIEVAL_K = 5
_NUTRIENTS = ("weight_g", "calories", "carbs", "protein", "fat")


def _words(s: str) -> set[str]:
    """Normalized words, singular forms included (tomatoes -> tomato, peppers -> pepper)."""
    out = set()
    for w in normalize(s).split():
        out.add(w)
        if w.endswith("es") and len(w) > 4:
            out.add(w[:-2])
        if w.endswith("s") and len(w) > 3:
            out.add(w[:-1])
    return out


def match_by_words(target: str, ingredients: list[IngredientWithNutrition]) -> list[int]:
    """Indexes of the ingredients the target names (whole words, head noun preferred)."""
    t = _words(target)
    if not t:
        return []
    core = {w for w in normalize(target).split()}
    hits = [i for i, ing in enumerate(ingredients) if core <= _words(ing.name)]
    if len(hits) > 1:
        head = [i for i in hits if core <= _words(re.split(",", ingredients[i].name)[0])]
        if head:
            hits = head
    return hits


def _scale(ing: IngredientWithNutrition, factor: float) -> IngredientWithNutrition:
    return ing.model_copy(update={k: round(getattr(ing, k) * factor, 1) for k in _NUTRIENTS})


async def _usda_row(db: AsyncSession, fdc_id: int) -> tuple[str, tuple[float, ...]]:
    row = (
        await db.execute(
            text(
                "SELECT description, calories, carbs, protein, fat FROM usda_foods "
                "WHERE fdc_id = :f"
            ),
            {"f": fdc_id},
        )
    ).one()
    return row[0], tuple(row[1:])


async def find_targets(
    db: AsyncSession, target: str, ingredients: list[IngredientWithNutrition]
) -> list[int]:
    hits = match_by_words(target, ingredients)
    if hits:
        return hits
    top = await retrieve_usda(db, target, k=RETRIEVAL_K)
    ids = [c.id for c in top]
    for fdc in ids:  # best retrieval hit that is in the dish
        found = [i for i, ing in enumerate(ingredients) if ing.usda_fdc_id == fdc]
        if found:
            return found
    return []


async def _grams(
    db: AsyncSession, fdc_id: int, mod: ParsedModification
) -> tuple[float, str | None]:
    p = await usda_portion(db, fdc_id, mod.amount, mod.unit)
    return p.grams, (p.assumptions[0] if p.assumptions else None)


async def apply_modifications(
    db: AsyncSession,
    ingredients: list[IngredientWithNutrition],
    mods: list[ParsedModification],
) -> tuple[list[IngredientWithNutrition], list[dict], list[str]]:
    """Returns (new ingredients, the modifications with what was done, notes for the user)."""
    ings = list(ingredients)
    done, notes = [], []
    for mod in mods:
        action = mod.action
        idx = await find_targets(db, mod.target, ings) if ings else []
        if action == "add" and idx:
            action = "extra"  # already in the dish: more of it
        entry = mod.model_dump() | {"applied": False, "ingredients": []}
        if action in ("remove", "extra", "less") and not idx:
            notes.append(f"'{mod.target}' is not in this dish's recipe: nothing changed")
        elif action == "remove":
            entry["ingredients"] = [ings[i].name for i in idx]
            ings = [ing for i, ing in enumerate(ings) if i not in idx]
            entry["applied"] = True
            notes.append(f"removed {mod.target}")
        elif action in ("extra", "less"):
            sign = 1 if action == "extra" else -1
            for i in idx:
                ing = ings[i]
                if mod.amount and ing.usda_fdc_id and ing.weight_g:
                    grams, _ = await _grams(db, ing.usda_fdc_id, mod)
                    factor = max(0.0, 1 + sign * grams / ing.weight_g)
                    note = f"{action} {mod.target}: {sign * grams:+g} g"
                else:
                    pct = EXTRA_DEFAULT if action == "extra" else LESS_DEFAULT
                    factor = 1 + sign * pct
                    note = f"{action} {mod.target}: assumed {sign * pct:+.0%}"
                ings[i] = _scale(ing, factor)
                entry["ingredients"].append(ing.name)
            entry["applied"] = True
            notes.append(note)
        else:  # add something the dish does not have
            top = await retrieve_usda(db, mod.target, k=1)
            if not top:
                notes.append(f"could not find '{mod.target}': not added")
            else:
                name, per100 = await _usda_row(db, top[0].id)
                grams, assumed = await _grams(db, top[0].id, mod)
                ings.append(usda_ingredient(top[0].id, name, per100, grams))
                entry["applied"] = True
                entry["ingredients"] = [name]
                notes.append(
                    f"added {mod.target} ({grams:g} g"
                    + (f", {assumed})" if assumed and not mod.amount else ")")
                )
        done.append(entry)
    return ings, done, notes

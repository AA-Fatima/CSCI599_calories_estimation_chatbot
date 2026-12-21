"""Modify step: target matching (pure) and applying changes to a real dish (database)."""

import asyncio

import pytest
from sqlalchemy import text

from app.matching.modify import apply_modifications, match_by_words
from app.matching.schemas import ParsedModification
from app.models.schemas import IngredientWithNutrition


def _ing(name, grams=100.0, kcal=100.0, fdc=None):
    return IngredientWithNutrition(
        name=name, weight_g=grams, usda_fdc_id=fdc, calories=kcal, carbs=1, protein=1, fat=1
    )


INGS = [
    _ing("Spices, pepper, black"),
    _ing("Peppers, sweet, red, raw"),
    _ing("Salt, table"),
    _ing("Butter, without salt"),
    _ing("Butter, unsalted"),
    _ing("Tomatoes, red, ripe, raw"),
]


def test_salt_does_not_match_unsalted():
    # "Butter, without salt" has the word too, but the head noun "Salt, table" wins
    assert match_by_words("salt", INGS) == [2]
    assert match_by_words("salt", [INGS[4]]) == []


def test_head_noun_wins():
    assert match_by_words("pepper", INGS) == [1]  # bell pepper, not black pepper
    assert match_by_words("black pepper", INGS) == [0]


def test_plural_and_case():
    assert match_by_words("Tomato", INGS) == [5]
    assert match_by_words("tomatoes", INGS) == [5]


def test_no_match():
    assert match_by_words("cheese", INGS) == []


# ---- on the database ------------------------------------------------------------


def _apply(mods, dish="chicken shawarma wrap"):
    from app.database import AsyncSessionLocal, engine

    async def go():
        try:
            async with AsyncSessionLocal() as db:
                ings = (
                    await db.execute(
                        text("SELECT ingredients FROM dishes WHERE dish_name = :n"), {"n": dish}
                    )
                ).scalar_one()
                base = [
                    IngredientWithNutrition(
                        name=i["name"],
                        weight_g=i["weight_g"],
                        usda_fdc_id=i.get("usda_fdc_id"),
                        calories=i["calories"],
                        carbs=i["carbs"],
                        protein=i["protein"],
                        fat=i["fat"],
                    )
                    for i in ings
                ]
                return base, await apply_modifications(db, base, mods)
        finally:
            await engine.dispose()

    try:
        return asyncio.run(go())
    except OSError as exc:
        pytest.skip(f"database not available: {exc}")


def _mod(action, target, amount=None, unit=None):
    return ParsedModification(action=action, target=target, amount=amount, unit=unit)


def _kcal(ings):
    return sum(i.calories for i in ings)


def _named(ings, word):
    return [i for i in ings if word in i.name.lower()]


def test_remove_fries():
    base, (ings, done, notes) = _apply([_mod("remove", "fries")])
    assert not _named(ings, "potatoes") and _named(base, "potatoes")
    assert done[0]["applied"] and _kcal(ings) < _kcal(base)
    assert notes == ["removed fries"]


def test_extra_without_amount_is_plus_50_percent_and_said():
    base, (ings, _, notes) = _apply([_mod("extra", "pickles")])
    before, after = _named(base, "pickles")[0], _named(ings, "pickles")[0]
    assert after.weight_g == pytest.approx(before.weight_g * 1.5, abs=0.1)
    assert "assumed +50%" in notes[0]


def test_extra_with_grams():
    base, (ings, _, _) = _apply([_mod("extra", "chicken", 50, "g")])
    before, after = _named(base, "chicken")[0], _named(ings, "chicken")[0]
    assert after.weight_g == pytest.approx(before.weight_g + 50, abs=0.1)


def test_less_without_amount_is_minus_50_percent():
    base, (ings, _, notes) = _apply([_mod("less", "mayonnaise")])
    assert _named(ings, "mayonnaise")[0].weight_g == pytest.approx(
        _named(base, "mayonnaise")[0].weight_g / 2, abs=0.1
    )
    assert "assumed -50%" in notes[0]


def test_add_something_new_via_usda():
    base, (ings, done, _) = _apply([_mod("add", "cheddar cheese", 30, "g")])
    assert len(ings) == len(base) + 1
    assert ings[-1].weight_g == pytest.approx(30) and "cheddar" in ings[-1].name.lower()
    assert done[0]["applied"]


def test_add_existing_ingredient_means_more_of_it():
    base, (ings, _, _) = _apply([_mod("add", "pickles")])
    assert len(ings) == len(base)
    assert _named(ings, "pickles")[0].weight_g > _named(base, "pickles")[0].weight_g


def test_remove_missing_ingredient_changes_nothing_and_says_so():
    base, (ings, done, notes) = _apply([_mod("remove", "pineapple")])
    assert _kcal(ings) == pytest.approx(_kcal(base))
    assert not done[0]["applied"] and "not in this dish" in notes[0]

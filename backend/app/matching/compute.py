"""Compute step: nutrition of one linked item from database values only."""

from __future__ import annotations

from app.models.schemas import IngredientWithNutrition, NutritionTotals


def _r(x: float) -> float:
    return round(x, 1)


def scale_dish(ingredients: list[dict], servings: float) -> list[IngredientWithNutrition]:
    """A dish's stored ingredients (one serving) times the number of servings."""
    return [
        IngredientWithNutrition(
            name=i.get("name") or "",
            weight_g=_r((i.get("weight_g") or 0) * servings),
            usda_fdc_id=i.get("usda_fdc_id"),
            calories=_r((i.get("calories") or 0) * servings),
            carbs=_r((i.get("carbs") or 0) * servings),
            protein=_r((i.get("protein") or 0) * servings),
            fat=_r((i.get("fat") or 0) * servings),
        )
        for i in ingredients
    ]


def usda_ingredient(
    fdc_id: int, name: str, per100: tuple[float, float, float, float], grams: float
) -> IngredientWithNutrition:
    """``per100`` = (kcal, carbs, protein, fat) per 100 g."""
    f = grams / 100.0
    kcal, carbs, protein, fat = per100
    return IngredientWithNutrition(
        name=name,
        weight_g=_r(grams),
        usda_fdc_id=fdc_id,
        calories=_r(kcal * f),
        carbs=_r(carbs * f),
        protein=_r(protein * f),
        fat=_r(fat * f),
    )


def totals(ingredients: list[IngredientWithNutrition]) -> NutritionTotals:
    return NutritionTotals(
        calories=_r(sum(i.calories for i in ingredients)),
        carbs=_r(sum(i.carbs for i in ingredients)),
        protein=_r(sum(i.protein for i in ingredients)),
        fat=_r(sum(i.fat for i in ingredients)),
    )

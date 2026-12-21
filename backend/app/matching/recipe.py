"""Not-found fallback: the LLM gives a typical recipe, each ingredient is linked to USDA
with the same retrieval (top-1), and the result is marked estimated."""

from __future__ import annotations

from dataclasses import dataclass

from loguru import logger
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLMProvider
from app.matching.compute import usda_ingredient
from app.matching.link import retrieve_usda
from app.matching.prompts import RECIPE_PROMPT, RECIPE_SCHEMA, RECIPE_SYSTEM, where
from app.matching.schemas import ParsedItem, RecipeAnswer
from app.models.schemas import IngredientWithNutrition


@dataclass
class Recipe:
    raw: list[dict]  # the LLM's ingredients {name, grams}
    ingredients: list[IngredientWithNutrition]  # linked to USDA, one serving
    missing: list[str]  # ingredients with no USDA match (not counted)


async def estimate_recipe(
    db: AsyncSession, provider: LLMProvider, item: ParsedItem, country: str | None
) -> Recipe | None:
    prompt = RECIPE_PROMPT.format(where=where(country), name=item.name, text=item.text)
    data = await provider.complete_json(RECIPE_SYSTEM, prompt, 600, RECIPE_SCHEMA)
    if data is None:
        return None
    try:
        answer = RecipeAnswer.model_validate(data)
    except ValidationError as e:
        logger.warning(f"recipe answer invalid: {e}")
        return None
    if not answer.ingredients:
        return None
    linked, missing = [], []
    for ing in answer.ingredients:
        top = await retrieve_usda(db, ing.name, k=1)
        if not top:
            missing.append(ing.name)
            continue
        row = (
            await db.execute(
                text("SELECT calories, carbs, protein, fat FROM usda_foods WHERE fdc_id = :f"),
                {"f": top[0].id},
            )
        ).one()
        linked.append(usda_ingredient(top[0].id, top[0].name, tuple(row), ing.grams))
    return Recipe([i.model_dump() for i in answer.ingredients], linked, missing)

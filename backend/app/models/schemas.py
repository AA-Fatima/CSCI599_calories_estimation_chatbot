"""Pydantic schemas for request/response models."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


class IngredientBase(BaseModel):
    """Base ingredient model."""

    name: str
    weight_g: float


class IngredientWithNutrition(IngredientBase):
    """Ingredient with nutritional information."""

    usda_fdc_id: int | None = None
    calories: float
    carbs: float
    protein: float
    fat: float


class ModificationAction(BaseModel):
    """Ingredient modification action."""

    action: Literal["remove", "add", "change_quantity"]
    ingredient: str
    new_weight_g: float | None = None


class GPTAnalysisResponse(BaseModel):
    """Response from GPT analysis."""

    dish_name: str
    dish_name_arabic: str | None = None
    is_single_ingredient: bool
    country_variant: str | None = None
    user_intent: Literal[
        "query_calories",
        "modify_dish",
        "add_ingredient",
        "remove_ingredient",
        "change_quantity",
        "unknown_dish",
    ]
    modifications: list[ModificationAction] = []
    ingredients_breakdown: list[IngredientBase] = []


class NutritionTotals(BaseModel):
    """Nutritional totals."""

    calories: float
    carbs: float
    protein: float
    fat: float


class ChatRequest(BaseModel):
    """Chat message request."""

    message: str
    session_id: str | None = None
    country: str | None = None


class ChatResponse(BaseModel):
    """Chat message response."""

    session_id: str
    dish_name: str
    dish_name_arabic: str | None = None
    ingredients: list[IngredientWithNutrition]
    totals: NutritionTotals
    source: Literal["dataset", "ai_estimated"]
    message: str


class DishBase(BaseModel):
    """Base dish model."""

    dish_name: str
    weight_g: float
    country: str
    ingredients: list[IngredientWithNutrition]


class DishCreate(DishBase):
    """Create dish model."""

    pass


class DishUpdate(DishBase):
    """Update dish model."""

    dish_id: int | None = None


class Dish(DishBase):
    """Dish model with ID."""

    dish_id: int
    calories: float
    date_accessed: str | None = None


class MissingDish(BaseModel):
    """Missing dish tracking."""

    dish_name: str
    dish_name_arabic: str | None = None
    country: str
    query_text: str
    gpt_response: dict[str, Any]
    ingredients: list[IngredientBase]
    query_count: int = 1
    first_queried: datetime
    last_queried: datetime


class CountryResponse(BaseModel):
    """Country list response."""

    countries: list[str]


class TestQuery(BaseModel):
    query: str
    country: str
    expected_calories: float
    expected_carbs: float | None = None
    expected_protein: float | None = None
    expected_fat: float | None = None


class AdminStatsResponse(BaseModel):
    """Admin dashboard statistics."""

    total_dishes: int
    missing_dishes_count: int
    queries_today: int
    countries: list[str]

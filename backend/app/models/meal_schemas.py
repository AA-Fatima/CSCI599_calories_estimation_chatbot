"""API models for the meal log (Stage 2)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from app.models.schemas import ChatItem, IngredientWithNutrition, NutritionTotals

Meal = Literal["breakfast", "lunch", "dinner", "snack"]


class MealLogIn(BaseModel):
    """ "Log it": the items of a v2 chat answer, as the client received them."""

    items: list[ChatItem] = Field(min_length=1, max_length=30)
    message: str | None = Field(None, max_length=2000)  # the user's chat message
    session_id: str | None = Field(None, max_length=36)
    meal: Meal | None = None  # chosen by the user
    parsed_meal: Meal | None = None  # ChatResponse.meal (said in the message)
    eaten_at: AwareDatetime | None = None  # default: now


class MealDetectOut(BaseModel):
    """The meal "log it" would pick now; the client pre-selects it and lets the user change it."""

    meal: Meal
    source: str  # user | keyword | parse | model | time_rule
    confidence: float | None = None
    needs_confirmation: bool = False


class MealUpdate(BaseModel):
    meal: Meal | None = None  # a user correction (saved as a label)
    eaten_at: AwareDatetime | None = None


class MealItemOut(BaseModel):
    text: str
    name: str
    status: str
    source: str | None
    match_id: str | None
    matched_name: str | None
    servings: float | None
    grams: float | None
    totals: NutritionTotals
    ingredients: list[IngredientWithNutrition]
    assumptions: list[str]


class MealEntryOut(BaseModel):
    id: int
    eaten_at: datetime
    local_date: date
    meal: Meal | None
    meal_source: str | None
    meal_confidence: float | None
    # The classifier was unsure: the client should ask, and send the answer as a PATCH
    # (it becomes a label).
    meal_needs_confirmation: bool = False
    message: str | None
    totals: NutritionTotals
    items: list[MealItemOut]


class DayLogOut(BaseModel):
    date: date
    entries: list[MealEntryOut]
    totals: NutritionTotals

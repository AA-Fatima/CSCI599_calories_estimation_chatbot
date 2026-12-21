"""Data passed between the pipeline steps (parse -> link -> select -> portion -> compute)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Meal = Literal["breakfast", "lunch", "dinner", "snack"]


class ParsedModification(BaseModel):
    action: Literal["add", "remove", "extra", "less"]
    target: str
    amount: float | None = None
    unit: str | None = None


class ParsedItem(BaseModel):
    """One food in the user's message, as the parse step understood it."""

    text: str  # the user's own words for this food, without quantity / modification words
    name: str  # plain English name, with no detail the user did not say
    kind: Literal["dish", "ingredient"] = "dish"
    quantity: float | None = None
    unit: str | None = None
    preparation: str | None = None
    modifications: list[ParsedModification] = Field(default_factory=list)

    @field_validator("text", "name")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be blank")
        return v.strip()


class ParsedMessage(BaseModel):
    is_food: bool = True
    items: list[ParsedItem] = Field(default_factory=list)
    meal: Meal | None = None


class Selection(BaseModel):
    """The select step's answer for one item."""

    item: int
    choice: str  # a candidate id such as "D12" / "U171413", or "not_found" / "ambiguous"
    alternatives: list[str] = Field(default_factory=list)
    reason: str = ""


class SelectionAnswer(BaseModel):
    selections: list[Selection]


class RecipeIngredient(BaseModel):
    name: str
    grams: float = Field(gt=0)


class RecipeAnswer(BaseModel):
    ingredients: list[RecipeIngredient]

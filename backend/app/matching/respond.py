"""Respond step: the user-facing text and the ChatResponse (old fields kept for the
current frontend)."""

from __future__ import annotations

from app.matching.compute import totals
from app.matching.pipeline import Analysis
from app.models.schemas import ChatItem, ChatResponse, NutritionTotals

NOT_FOOD = (
    "I can estimate calories for foods and dishes. "
    "Tell me what you ate, e.g. '2 kebbe w tabbouleh'."
)
TRY_AGAIN = "Sorry, I couldn't process that right now. Please try again in a moment."
DB_ONLY = (
    "Our AI service is not available right now, so I could only look up exact dish names. "
    "Please try again in a moment."
)


def _amount(i: ChatItem) -> str:
    if i.source == "usda" and i.grams:
        return f"{i.grams:g} g"
    if i.servings is not None:
        s = i.servings
        return f"{s:g} serving" + ("" if s == 1 else "s")
    return ""


def _line(i: ChatItem) -> str:
    if i.status == "ask":
        what = i.family or i.text
        names = ", ".join(o.name for o in i.options[:6])
        return f"- {i.text}: which {what} did you mean? {names}"
    if i.status == "error":
        return f"- {i.text}: I couldn't work this one out, please rephrase it."
    name = i.matched_name or i.name
    kcal = i.totals.calories if i.totals else 0
    line = f"- {name} ({_amount(i)}): {kcal:g} kcal"
    if i.status == "estimated":
        line += " (estimated)"
    if i.method == "family_default" and i.options:
        line += f". Not this one? Also: {', '.join(o.name for o in i.options[:3])}"
    return line


def build_message(a: Analysis) -> str:
    if a.status == "not_food":
        return NOT_FOOD
    if a.status == "error":
        return DB_ONLY if a.parse_failed else TRY_AGAIN
    counted = [i for i in a.items if i.totals]
    lines = [_line(i) for i in a.items]
    if len(counted) > 1:
        lines.append(f"Total: {sum(i.totals.calories for i in counted):.0f} kcal")
    notes = [n for i in a.items for n in i.assumptions]
    if notes:
        lines.append("Notes: " + "; ".join(dict.fromkeys(notes)) + ".")
    if a.parse_failed and any(i.status == "error" for i in a.items):
        lines.append(DB_ONLY)
    return "\n".join(lines)


def build_response(a: Analysis, session_id: str) -> ChatResponse:
    counted = [i for i in a.items if i.totals]
    ingredients = [ing for i in counted for ing in i.ingredients]
    names = [i.matched_name or i.name for i in counted]
    return ChatResponse(
        session_id=session_id,
        dish_name=" + ".join(names) if names else "",
        ingredients=ingredients,
        totals=totals(ingredients)
        if ingredients
        else NutritionTotals(calories=0, carbs=0, protein=0, fat=0),
        source="ai_estimated" if any(i.status == "estimated" for i in a.items) else "dataset",
        message=build_message(a),
        status=a.status,
        items=a.items,
        meal=a.meal,
        assumptions=list(dict.fromkeys(n for i in a.items for n in i.assumptions)),
        provider=a.provider,
    )


def error_response(session_id: str) -> ChatResponse:
    return ChatResponse(
        session_id=session_id,
        dish_name="",
        ingredients=[],
        totals=NutritionTotals(calories=0, carbs=0, protein=0, fat=0),
        source="dataset",
        message=TRY_AGAIN,
        status="error",
    )

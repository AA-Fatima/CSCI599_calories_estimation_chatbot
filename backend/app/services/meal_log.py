"""Meal log: turn a "log it" request into an entry, and read a day back.

Logging is explicit: the client sends the items of a v2 chat answer. Only foods with
nutrition (matched or estimated) can be logged. Item totals are recomputed from the
item's ingredients when it has them, so an entry always adds up."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.matching.compute import totals as sum_totals
from app.models.database import MealEntry, MealEntryItem, User
from app.models.meal_schemas import DayLogOut, MealEntryOut, MealItemOut, MealLogIn
from app.models.schemas import ChatItem, NutritionTotals

LOGGABLE = ("matched", "estimated")
MAX_FUTURE = timedelta(minutes=10)  # clock differences between device and server
MACROS = ("calories", "carbs", "protein", "fat")


def user_zone(user: User) -> ZoneInfo:
    return ZoneInfo(user.timezone) if user.timezone else ZoneInfo("UTC")


def _item_totals(item: ChatItem) -> NutritionTotals:
    if item.ingredients:
        return sum_totals(item.ingredients)
    if item.totals is None:
        raise HTTPException(422, f"item {item.text!r} has no nutrition to log")
    return item.totals


def build_entry(user: User, body: MealLogIn, now: datetime | None = None) -> MealEntry:
    now = now or datetime.now(UTC)
    bad = [i.text for i in body.items if i.status not in LOGGABLE]
    if bad:
        raise HTTPException(422, f"only matched or estimated foods can be logged: {bad}")
    eaten_at = body.eaten_at or now
    if eaten_at > now + MAX_FUTURE:
        raise HTTPException(422, "eaten_at is in the future")

    items = []
    for n, i in enumerate(body.items):
        t = _item_totals(i)
        items.append(
            MealEntryItem(
                position=n, text=i.text, name=i.name, status=i.status, source=i.source,
                match_id=i.match_id, matched_name=i.matched_name, servings=i.servings,
                grams=i.grams, **t.model_dump(),
                ingredients=[g.model_dump() for g in i.ingredients],
                assumptions=list(i.assumptions),
            )
        )  # fmt: skip
    meal, source = (body.meal, "user") if body.meal else (body.parsed_meal, "parse")
    return MealEntry(
        user_id=user.id,
        eaten_at=eaten_at,
        local_date=eaten_at.astimezone(user_zone(user)).date(),
        meal=meal,
        meal_source=source if meal else None,
        message=body.message,
        session_id=body.session_id,
        items=items,
        **{m: round(sum(getattr(it, m) for it in items), 1) for m in MACROS},
    )


def entry_out(e: MealEntry) -> MealEntryOut:
    return MealEntryOut(
        id=e.id,
        eaten_at=e.eaten_at,
        local_date=e.local_date,
        meal=e.meal,
        meal_source=e.meal_source,
        meal_confidence=e.meal_confidence,
        message=e.message,
        totals=NutritionTotals(**{m: getattr(e, m) for m in MACROS}),
        items=[
            MealItemOut(
                text=i.text, name=i.name, status=i.status, source=i.source,
                match_id=i.match_id, matched_name=i.matched_name, servings=i.servings,
                grams=i.grams, totals=NutritionTotals(**{m: getattr(i, m) for m in MACROS}),
                ingredients=i.ingredients, assumptions=i.assumptions,
            )
            for i in e.items
        ],
    )  # fmt: skip


def day_out(day, entries: list[MealEntry]) -> DayLogOut:
    return DayLogOut(
        date=day,
        entries=[entry_out(e) for e in entries],
        totals=NutritionTotals(
            **{m: round(sum(getattr(e, m) for e in entries), 1) for m in MACROS}
        ),
    )

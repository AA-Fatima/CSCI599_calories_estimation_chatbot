"""Meal log: turn a "log it" request into an entry, and read a day back.

Logging is explicit: the client sends the items of a v2 chat answer. Only foods with
nutrition (matched or estimated) can be logged. Item totals are recomputed from the
item's ingredients when it has them, so an entry always adds up. The meal is decided by
app/meals/detect.py; whenever the user chooses or corrects it, a label is saved."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.matching.compute import totals as sum_totals
from app.meals.detect import decide, load_model, needs_confirmation
from app.meals.model import Habits, MealExample, habits_of
from app.models.database import MealEntry, MealEntryItem, MealLabel, User
from app.models.meal_schemas import DayLogOut, MealEntryOut, MealItemOut, MealLogIn
from app.models.schemas import ChatItem, NutritionTotals
from app.repositories.meals import MealsRepository

LOGGABLE = ("matched", "estimated")
HABIT_DAYS = 90  # how far back the user's own meals count as habits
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
    return MealEntry(
        user_id=user.id,
        eaten_at=eaten_at,
        local_date=eaten_at.astimezone(user_zone(user)).date(),
        message=body.message,
        session_id=body.session_id,
        items=items,
        **{m: round(sum(getattr(it, m) for it in items), 1) for m in MACROS},
    )


def example_for(user: User, e: MealEntry) -> MealExample:
    """The meal classifier's view of an entry: local time, energy and the user's words."""
    local = e.eaten_at.astimezone(user_zone(user))
    return MealExample(
        local_hour=local.hour + local.minute / 60,
        weekday=local.weekday(),
        kcal=e.calories,
        food_text="; ".join(i.text for i in e.items),
        country=user.country,
        user_id=str(user.id),
    )


async def user_habits(db: AsyncSession, user: User, before: datetime) -> Habits | None:
    """The user's usual hour per meal, from their own logged meals before ``before``."""
    rows = (
        await db.execute(
            select(MealEntry.eaten_at, MealEntry.meal).where(
                MealEntry.user_id == user.id,
                MealEntry.meal.is_not(None),
                MealEntry.eaten_at < before,
                MealEntry.eaten_at >= before - timedelta(days=HABIT_DAYS),
            )
        )
    ).all()
    zone = user_zone(user)
    xs = [MealExample((t := at.astimezone(zone)).hour + t.minute / 60, t.weekday(), 0, "",
                      user.country, str(user.id)) for at, _ in rows]  # fmt: skip
    return habits_of(xs, [m for _, m in rows]).get(str(user.id))


async def save_label(db: AsyncSession, user: User, e: MealEntry) -> None:
    """A user choice / correction becomes (or updates) this entry's label."""
    x = example_for(user, e)
    label = await db.scalar(select(MealLabel).where(MealLabel.entry_id == e.id))
    if label is None:
        label = MealLabel(user_id=user.id, entry_id=e.id, source="user")
        db.add(label)
    label.label = e.meal
    label.local_date = e.local_date
    label.local_hour, label.weekday, label.kcal = x.local_hour, x.weekday, x.kcal
    label.food_text, label.country = x.food_text, x.country
    await db.flush()


async def detect_meal(db: AsyncSession, user: User, entry: MealEntry, body: MealLogIn):
    """The meal decision for an (unsaved) entry: the same code for "log it" and its preview."""
    model = load_model(settings.meal_model_path)
    habits = await user_habits(db, user, entry.eaten_at) if model is not None else None
    return decide(
        example_for(user, entry), body.message, body.meal, body.parsed_meal, model, habits
    )


async def create_entry(db: AsyncSession, user: User, body: MealLogIn) -> MealEntry:
    entry = build_entry(user, body)
    d = await detect_meal(db, user, entry, body)
    entry.meal, entry.meal_source, entry.meal_confidence = d.meal, d.source, d.confidence
    entry = await MealsRepository(db).add(entry)
    if d.source == "user":
        await save_label(db, user, entry)
    return entry


def entry_out(e: MealEntry) -> MealEntryOut:
    return MealEntryOut(
        id=e.id,
        eaten_at=e.eaten_at,
        local_date=e.local_date,
        meal=e.meal,
        meal_source=e.meal_source,
        meal_confidence=e.meal_confidence,
        meal_needs_confirmation=needs_confirmation(e.meal_source, e.meal_confidence),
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

"""Meal log: explicit "log it" from the client, a day's log, corrections, delete.

Identity: X-User-Id (DEVELOPMENT ONLY, see app/api/deps.py)."""

from __future__ import annotations

from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_database
from app.meals.detect import needs_confirmation
from app.models.database import User
from app.models.meal_schemas import (
    DayLogOut,
    MealDetectOut,
    MealEntryOut,
    MealLogIn,
    MealUpdate,
)
from app.repositories.meals import MealsRepository
from app.services.meal_log import (
    MAX_FUTURE,
    build_entry,
    create_entry,
    day_out,
    detect_meal,
    entry_out,
    save_label,
    user_zone,
)

router = APIRouter(prefix="/meals", tags=["meals"])


@router.post("", response_model=MealEntryOut, status_code=status.HTTP_201_CREATED)
async def log_meal(
    body: MealLogIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
) -> MealEntryOut:
    entry = await create_entry(db, user, body)
    return entry_out(await MealsRepository(db).get(user.id, entry.id))


@router.post("/detect", response_model=MealDetectOut)
async def detect(
    body: MealLogIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
) -> MealDetectOut:
    """Preview of the meal "log it" would choose (nothing is saved)."""
    d = await detect_meal(db, user, build_entry(user, body), body)
    return MealDetectOut(meal=d.meal, source=d.source, confidence=d.confidence,
                         needs_confirmation=needs_confirmation(d.source, d.confidence))  # fmt: skip


@router.get("", response_model=DayLogOut)
async def day_log(
    day: date | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
) -> DayLogOut:
    """The entries of one local date (default: today in the user's time zone)."""
    day = day or datetime.now(user_zone(user)).date()
    return day_out(day, await MealsRepository(db).for_day(user.id, day))


async def _own_entry(db: AsyncSession, user: User, entry_id: int):
    entry = await MealsRepository(db).get(user.id, entry_id)
    if entry is None:
        raise HTTPException(404, "no such entry")
    return entry


@router.patch("/{entry_id}", response_model=MealEntryOut)
async def update_meal(
    entry_id: int,
    body: MealUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
) -> MealEntryOut:
    entry = await _own_entry(db, user, entry_id)
    if body.eaten_at is not None:
        if body.eaten_at > datetime.now(UTC) + MAX_FUTURE:
            raise HTTPException(422, "eaten_at is in the future")
        entry.eaten_at = body.eaten_at
        entry.local_date = body.eaten_at.astimezone(user_zone(user)).date()
    if body.meal is not None:
        entry.meal, entry.meal_source, entry.meal_confidence = body.meal, "user", None
    await db.flush()
    if entry.meal_source == "user":  # a correction, or a moved user-chosen meal
        await save_label(db, user, entry)
    return entry_out(await MealsRepository(db).get(user.id, entry_id))


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_meal(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
) -> Response:
    await MealsRepository(db).delete(await _own_entry(db, user, entry_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)

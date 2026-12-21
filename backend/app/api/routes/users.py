"""Users, profiles and daily targets (Stage 2).

Identity is the X-User-Id header for now: DEVELOPMENT ONLY, real auth is required before
any deployment (CLAUDE.md, Stage 2)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_database
from app.meals.windows import windows_for
from app.models.database import User
from app.models.user_schemas import (
    DayOut,
    ProfileIn,
    ProfileOut,
    TargetsOut,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.repositories.meals import MealsRepository
from app.repositories.users import UsersRepository
from app.services import targets
from app.services.gap import compute_gap
from app.services.meal_log import MACROS, day_out, user_zone

router = APIRouter(prefix="/users", tags=["users"])


def user_today(user: User) -> date:
    """Today in the user's time zone (UTC when it is not known)."""
    return datetime.now(ZoneInfo(user.timezone) if user.timezone else UTC).date()


def targets_for(user: User) -> TargetsOut | None:
    p = user.profile
    if p is None:
        return None
    t = targets.compute(p.sex, p.birth_date, p.height_cm, p.weight_kg, p.activity_level,
                        p.goal, user_today(user))  # fmt: skip
    return TargetsOut(**vars(t))


def _out(user: User) -> UserOut:
    p = user.profile
    return UserOut(
        user_id=user.id,
        country=user.country,
        timezone=user.timezone,
        created_at=user.created_at,
        profile=ProfileOut.model_validate(p, from_attributes=True) if p else None,
        targets=targets_for(user),
    )


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, db: AsyncSession = Depends(get_database)) -> UserOut:
    """A new user id; the client keeps it and sends it as X-User-Id."""
    user = await UsersRepository(db).create(body.country, body.timezone)
    return _out(user)


@router.get("/me", response_model=UserOut)
async def get_me(user: User = Depends(get_current_user)) -> UserOut:
    return _out(user)


@router.patch("/me", response_model=UserOut)
async def update_me(
    body: UserUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
) -> UserOut:
    await UsersRepository(db).update(user, **body.model_dump(exclude_unset=True))
    return _out(user)


@router.put("/me/profile", response_model=UserOut)
async def put_profile(
    body: ProfileIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
) -> UserOut:
    age = targets.age_on(body.birth_date, user_today(user))
    if age < targets.MIN_AGE:
        raise HTTPException(422, f"targets are for adults ({targets.MIN_AGE}+) only")
    if age > 120:
        raise HTTPException(422, "birth_date is not plausible")
    await UsersRepository(db).set_profile(user, **body.model_dump())
    return _out(user)


@router.get("/me/targets", response_model=TargetsOut)
async def get_targets(user: User = Depends(get_current_user)) -> TargetsOut:
    t = targets_for(user)
    if t is None:
        raise HTTPException(404, "no profile yet: PUT /api/users/me/profile first")
    return t


@router.get("/me/day", response_model=DayOut)
async def get_day(
    day: date | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
) -> DayOut:
    """The day's log and its gap to the targets (default: today in the user's time zone).

    Meal windows and shares come from data/meal_windows.csv for the user's country, or
    the "*" row when there is none."""
    now = datetime.now(user_zone(user))
    day = day or now.date()
    if day > now.date():
        raise HTTPException(422, "that day has not started yet")
    entries = await MealsRepository(db).for_day(user.id, day)
    out = DayOut(date=day, log=day_out(day, entries))
    t = targets_for(user)
    if t is None:
        out.notes.append("Add a profile to see your targets and today's gap.")
        return out
    out.targets = t
    out.gap = compute_gap(
        day,
        now,
        t.model_dump(),
        [{"meal": e.meal, **{m: getattr(e, m) for m in MACROS}} for e in entries],
        windows_for(user.country),
        user.profile.weight_kg,
    )
    if day < now.date():
        out.notes.append("Targets use your current profile.")
    return out

"""API models for users, profiles and targets (Stage 2)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator

from app.models.meal_schemas import DayLogOut
from app.services.gap import DayGap

Sex = Literal["female", "male"]
Activity = Literal["sedentary", "light", "moderate", "active", "very_active"]
Goal = Literal["lose", "maintain", "gain"]


def _check_timezone(v: str | None) -> str | None:
    if v is None:
        return v
    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError(f"unknown time zone: {v!r} (use an IANA name like 'Asia/Beirut')") from e
    return v


class UserCreate(BaseModel):
    country: str | None = Field(None, max_length=100)
    timezone: str | None = Field(None, max_length=64)

    _tz = field_validator("timezone")(_check_timezone)


class UserUpdate(UserCreate):
    """Only the fields sent are changed."""


class ProfileIn(BaseModel):
    sex: Sex
    birth_date: date
    height_cm: float = Field(ge=100, le=250)
    weight_kg: float = Field(ge=25, le=350)
    activity_level: Activity
    goal: Goal = "maintain"


class ProfileOut(ProfileIn):
    updated_at: datetime


class TargetsOut(BaseModel):
    age: int
    bmi: float
    bmi_category: str
    bmr: float
    tdee: float
    calories: float
    protein_g: float
    fat_g: float
    carbs_g: float
    notes: list[str] = []
    estimate_note: str = (
        "Estimates from standard equations, not medical advice. "
        "Ask a doctor or dietitian before changing your diet."
    )


class UserOut(BaseModel):
    user_id: UUID
    country: str | None
    timezone: str | None
    created_at: datetime
    profile: ProfileOut | None = None
    targets: TargetsOut | None = None


class DayOut(BaseModel):
    """A day: the log, the targets and the gap (gap and targets need a profile)."""

    date: date
    log: DayLogOut
    targets: TargetsOut | None = None
    gap: DayGap | None = None
    notes: list[str] = []

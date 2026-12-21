"""Meal log repository."""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.database import MealEntry


class MealsRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def add(self, entry: MealEntry) -> MealEntry:
        self.db.add(entry)
        await self.db.flush()
        return await self.get(entry.user_id, entry.id)

    async def get(self, user_id: uuid.UUID, entry_id: int) -> MealEntry | None:
        """The entry, only if it belongs to the user."""
        return await self.db.scalar(
            select(MealEntry)
            .where(MealEntry.id == entry_id, MealEntry.user_id == user_id)
            .options(selectinload(MealEntry.items))
            .execution_options(populate_existing=True)
        )

    async def for_day(self, user_id: uuid.UUID, day: date) -> list[MealEntry]:
        rows = await self.db.scalars(
            select(MealEntry)
            .where(MealEntry.user_id == user_id, MealEntry.local_date == day)
            .options(selectinload(MealEntry.items))
            .order_by(MealEntry.eaten_at, MealEntry.id)
        )
        return list(rows)

    async def delete(self, entry: MealEntry) -> None:
        await self.db.delete(entry)
        await self.db.flush()

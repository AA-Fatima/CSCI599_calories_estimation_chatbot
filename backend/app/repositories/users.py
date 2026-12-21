"""Users and profiles repository."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.database import User, UserProfile


class UsersRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(self, country: str | None, timezone: str | None) -> User:
        user = User(id=uuid.uuid4(), country=country, timezone=timezone)
        self.db.add(user)
        await self.db.flush()
        await self.db.refresh(user, ["profile"])
        return user

    async def get(self, user_id: uuid.UUID) -> User | None:
        return await self.db.scalar(
            select(User).where(User.id == user_id).options(selectinload(User.profile))
        )

    async def touch(self, user: User) -> None:
        user.last_seen_at = datetime.now(UTC)
        await self.db.flush()

    async def update(self, user: User, **fields) -> User:
        for k, v in fields.items():
            setattr(user, k, v)
        await self.db.flush()
        return user

    async def set_profile(self, user: User, **fields) -> UserProfile:
        if user.profile is None:
            user.profile = UserProfile(user_id=user.id, **fields)
        else:
            for k, v in fields.items():
                setattr(user.profile, k, v)
        await self.db.flush()
        await self.db.refresh(user.profile)
        return user.profile

"""API dependencies."""

import uuid
from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db


async def get_database() -> AsyncGenerator[AsyncSession, None]:
    """Get database session dependency."""
    async for session in get_db():
        yield session


async def get_current_user(
    x_user_id: Annotated[str | None, Header()] = None,
    db: AsyncSession = Depends(get_database),
):
    """The user named by the X-User-Id header.

    DEVELOPMENT ONLY: the id works like a bearer token, with no password. Real auth (JWT,
    argon2, see CLAUDE.md Stage 2) is required before any deployment.
    """
    from app.repositories.users import UsersRepository

    try:
        user_id = uuid.UUID(x_user_id or "")
    except ValueError:
        raise HTTPException(401, "missing or invalid X-User-Id header") from None
    repo = UsersRepository(db)
    user = await repo.get(user_id)
    if user is None:
        raise HTTPException(401, "unknown user")
    await repo.touch(user)
    return user

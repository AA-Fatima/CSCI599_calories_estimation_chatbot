"""Chat service for the v2 pipeline (``CHAT_PIPELINE=v2``): session, analysis, response.

Never raises to the route: any failure becomes a status="error" response. LLM calls go
through a ProviderChain (primary -> fallback -> database only); evaluation runs call the
pipeline with a single provider instead."""

from __future__ import annotations

import uuid

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import build_chat_chain
from app.matching.pipeline import Pipeline
from app.matching.respond import build_response, error_response
from app.models.schemas import ChatRequest, ChatResponse
from app.repositories.sessions import SessionsRepository


async def process_message(request: ChatRequest, db: AsyncSession) -> ChatResponse:
    session_id = request.session_id or str(uuid.uuid4())
    try:
        sessions = SessionsRepository(db)
        session = await sessions.get(session_id) if request.session_id else None
        if session is None:
            session = await sessions.create(session_id, request.country)
        # The user's choice; None when unknown (no default country).
        country = request.country or session.country
        # Primary -> fallback provider -> database only, within one time budget.
        pipeline = Pipeline(build_chat_chain())
        analysis = await pipeline.analyze(db, request.message, country, session_id)
        response = build_response(analysis, session_id)
        await sessions.add_to_history(session_id, request.message, response.message)
        if response.items and response.items[0].matched_name:
            first = response.items[0]
            await sessions.update(
                session_id,
                last_dish=first.matched_name,
                last_dish_ingredients=[i.model_dump() for i in first.ingredients],
            )
        return response
    except Exception:
        logger.exception("v2 pipeline failed")
        await db.rollback()
        return error_response(session_id)

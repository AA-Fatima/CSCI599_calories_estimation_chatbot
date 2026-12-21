"""Chat API routes."""

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_database
from app.config import settings
from app.models.schemas import ChatRequest, ChatResponse
from app.services import chat_v2
from app.services.chat_service import chat_service

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
async def send_message(request: ChatRequest, db: AsyncSession = Depends(get_database)):
    """
    Send a message to the chatbot.

    Args:
        request: Chat request with message, session_id, and country
        db: Database session

    Returns:
        Chat response with nutritional breakdown
    """
    if settings.chat_pipeline == "v2":
        return await chat_v2.process_message(request, db)  # never raises
    try:
        response = await chat_service.process_message(request, db)
        return response
    except Exception:
        # Log the full error server-side; never send internal details to the client.
        logger.exception("Failed to process chat message")
        raise HTTPException(
            status_code=500,
            detail="Sorry, something went wrong while processing your message. Please try again.",
        ) from None


@router.get("/history/{session_id}")
async def get_history(session_id: str, db: AsyncSession = Depends(get_database)):
    """
    Get conversation history for a session.

    Args:
        session_id: Session ID
        db: Database session

    Returns:
        Conversation history
    """
    from app.repositories.sessions import SessionsRepository

    sessions_repo = SessionsRepository(db)
    session = await sessions_repo.get(session_id)

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    history = await sessions_repo.get_history(session_id)

    return {
        "history": [
            {"user": h.user_message, "bot": h.bot_response, "timestamp": h.timestamp.isoformat()}
            for h in history
        ]
    }

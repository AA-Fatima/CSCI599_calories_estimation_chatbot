"""SQLAlchemy database models.

The schema is managed by Alembic (backend/alembic/versions). After changing a
model, generate a migration:  alembic revision --autogenerate -m "..."
"""

from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import relationship

from app.config import settings
from app.database import Base


def utcnow() -> datetime:
    """Current time, timezone-aware (UTC)."""
    return datetime.now(UTC)


def _hnsw_cosine(name: str) -> Index:
    """HNSW index for cosine-distance search on an ``embedding`` column."""
    return Index(
        name,
        "embedding",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


class Dish(Base):
    """Dish with ingredients and an embedding of its name for semantic search."""

    __tablename__ = "dishes"

    id = Column(Integer, primary_key=True)
    dish_name = Column(String(255), nullable=False, index=True)
    dish_name_arabic = Column(String(255), nullable=True)
    country = Column(String(100), nullable=False, index=True)

    # List of {usda_fdc_id, name, weight_g, calories, protein, carbs, fat}
    ingredients = Column(JSON, nullable=False)

    # Nutritional totals (sum of ingredients)
    total_calories = Column(Float, nullable=True)
    total_carbs = Column(Float, nullable=True)
    total_protein = Column(Float, nullable=True)
    total_fat = Column(Float, nullable=True)

    embedding = Column(Vector(settings.embedding_dimension), nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (_hnsw_cosine("idx_dishes_embedding"),)


class USDAFood(Base):
    """USDA food (Foundation or SR Legacy) with an embedding of its description."""

    __tablename__ = "usda_foods"

    id = Column(Integer, primary_key=True)
    fdc_id = Column(Integer, nullable=False, unique=True)
    description = Column(String(500), nullable=False)
    description_lower = Column(String(500), nullable=False, index=True)

    # Nutrition per 100 g (see DATA_SOURCES.md). No defaults: a missing value is
    # unknown, never zero.
    calories = Column(Float, nullable=False)
    protein = Column(Float, nullable=False)
    carbs = Column(Float, nullable=False)
    fat = Column(Float, nullable=False)

    # "foundation" or "sr_legacy"
    source = Column(String(100), nullable=False)

    embedding = Column(Vector(settings.embedding_dimension), nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    __table_args__ = (_hnsw_cosine("idx_usda_embedding"),)


class ChatSession(Base):
    """Persistent chat session."""

    __tablename__ = "chat_sessions"

    id = Column(Integer, primary_key=True)
    session_id = Column(String(36), unique=True, nullable=False)
    country = Column(String(100), nullable=True)

    # Last interaction context
    last_dish = Column(String(255), nullable=True)
    last_dish_ingredients = Column(JSON, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_activity = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    conversation_history = relationship(
        "ConversationHistory", back_populates="session", cascade="all, delete-orphan"
    )


class ConversationHistory(Base):
    """One user message and the bot's response."""

    __tablename__ = "conversation_history"

    id = Column(Integer, primary_key=True)
    session_id = Column(
        String(36),
        ForeignKey("chat_sessions.session_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    user_message = Column(Text, nullable=False)
    bot_response = Column(Text, nullable=False)

    timestamp = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    session = relationship("ChatSession", back_populates="conversation_history")


class MissingDish(Base):
    """Dish asked for but not in the database, kept for admin review."""

    __tablename__ = "missing_dishes"

    id = Column(Integer, primary_key=True)
    dish_name = Column(String(255), nullable=False)
    dish_name_arabic = Column(String(255), nullable=True)
    country = Column(String(100), nullable=False, index=True)

    query_text = Column(Text, nullable=False)
    gpt_response = Column(JSON, nullable=True)
    ingredients = Column(JSON, nullable=True)

    query_count = Column(Integer, default=1, nullable=False)
    first_queried = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    last_queried = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    # pending, reviewed, added
    status = Column(String(50), default="pending", nullable=False, index=True)

    __table_args__ = (Index("idx_dish_country", "dish_name", "country"),)

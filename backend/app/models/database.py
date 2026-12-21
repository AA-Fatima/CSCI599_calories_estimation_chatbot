"""SQLAlchemy database models.

The schema is managed by Alembic (backend/alembic/versions). After changing a
model, generate a migration:  alembic revision --autogenerate -m "..."
"""

from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.config import settings
from app.database import Base
from app.matching.normalize import normalize


def utcnow() -> datetime:
    """Current time, timezone-aware (UTC)."""
    return datetime.now(UTC)


def _trgm(name: str, column: str) -> Index:
    """GIN trigram index (pg_trgm) for fuzzy matching on a normalized text column."""
    return Index(name, column, postgresql_using="gin", postgresql_ops={column: "gin_trgm_ops"})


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
    # normalize(dish_name), kept in sync by the listener at the end of this file.
    name_norm = Column(String(255), nullable=True, index=True)
    family_id = Column(
        Integer,
        ForeignKey("dish_families.id", ondelete="SET NULL", name="fk_dishes_family_id"),
        nullable=True,
        index=True,
    )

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

    __table_args__ = (
        _hnsw_cosine("idx_dishes_embedding"),
        _trgm("idx_dishes_name_trgm", "name_norm"),
    )


class USDAFood(Base):
    """USDA food (Foundation or SR Legacy) with an embedding of its description."""

    __tablename__ = "usda_foods"

    id = Column(Integer, primary_key=True)
    fdc_id = Column(Integer, nullable=False, unique=True)
    description = Column(String(500), nullable=False)
    description_lower = Column(String(500), nullable=False, index=True)
    description_norm = Column(String(500), nullable=True, index=True)  # normalize(description)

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

    __table_args__ = (
        _hnsw_cosine("idx_usda_embedding"),
        _trgm("idx_usda_description_trgm", "description_norm"),
    )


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


# ---- Users (Stage 2) ---------------------------------------------------------------------
#
# Designed so auth can be added without moving data: users.id is a server-made UUID that
# never changes and everything references it. Credentials will live in their own table
# (user_credentials: user_id, email, argon2 hash). Until then the client keeps the id and
# sends it as X-User-Id: development only, real auth is required before any deployment.

SEXES = ("female", "male")  # what the Mifflin-St Jeor equation distinguishes
ACTIVITY_LEVELS = ("sedentary", "light", "moderate", "active", "very_active")
GOALS = ("lose", "maintain", "gain")


def _one_of(table: str, column: str, values: tuple[str, ...]) -> CheckConstraint:
    return CheckConstraint(
        f"{column} IN ({', '.join(repr(v) for v in values)})", name=f"ck_{table}_{column}"
    )


class User(Base):
    """A person using the app; no credentials yet (see the note above)."""

    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True)  # uuid4, made by the server
    country = Column(String(100), nullable=True)  # the user's choice; never a default
    timezone = Column(String(64), nullable=True)  # IANA name from the device
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_seen_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    profile = relationship(
        "UserProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


class UserProfile(Base):
    """Body data for the targets. Birth date, not age, so the age stays right over time.
    Targets are computed when read (app/services/targets.py), never stored."""

    __tablename__ = "user_profiles"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
                     primary_key=True)  # fmt: skip
    sex = Column(String(10), nullable=False)
    birth_date = Column(Date, nullable=False)
    height_cm = Column(Float, nullable=False)
    weight_kg = Column(Float, nullable=False)
    activity_level = Column(String(20), nullable=False)
    goal = Column(String(10), nullable=False, default="maintain")
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    user = relationship("User", back_populates="profile")

    __table_args__ = (
        _one_of("user_profiles", "sex", SEXES),
        _one_of("user_profiles", "activity_level", ACTIVITY_LEVELS),
        _one_of("user_profiles", "goal", GOALS),
    )


MEALS = ("breakfast", "lunch", "dinner", "snack")
# How an entry's meal was decided: the user chose it, a keyword in the text, the parse
# step's meal, the classifier, or the time-only rule.
MEAL_SOURCES = ("user", "keyword", "parse", "model", "time_rule")


class MealEntry(Base):
    """One "log it" from the client: what was eaten at one time, with its meal.

    Logging is explicit (never automatic from the chat). ``local_date`` is the date in the
    user's time zone at ``eaten_at``, so a day's log does not depend on UTC."""

    __tablename__ = "meal_entries"

    id = Column(Integer, primary_key=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
                     nullable=False)  # fmt: skip
    eaten_at = Column(DateTime(timezone=True), nullable=False)
    local_date = Column(Date, nullable=False)
    meal = Column(String(10), nullable=True)  # None only until meal detection exists
    meal_source = Column(String(10), nullable=True)
    meal_confidence = Column(Float, nullable=True)
    message = Column(Text, nullable=True)  # the user's original chat message
    session_id = Column(String(36), nullable=True)
    calories = Column(Float, nullable=False)
    carbs = Column(Float, nullable=False)
    protein = Column(Float, nullable=False)
    fat = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    items = relationship(
        "MealEntryItem",
        back_populates="entry",
        cascade="all, delete-orphan",
        order_by="MealEntryItem.position",
    )

    __table_args__ = (
        Index("ix_meal_entries_user_date", "user_id", "local_date"),
        CheckConstraint(f"meal IS NULL OR meal IN {MEALS!r}", name="ck_meal_entries_meal"),
        CheckConstraint(
            f"meal_source IS NULL OR meal_source IN {MEAL_SOURCES!r}",
            name="ck_meal_entries_meal_source",
        ),
    )


class MealEntryItem(Base):
    """One food of an entry, as the v2 chat answer linked it (a copy, so later changes to
    a dish do not rewrite what the user logged)."""

    __tablename__ = "meal_entry_items"

    id = Column(Integer, primary_key=True)
    entry_id = Column(Integer, ForeignKey("meal_entries.id", ondelete="CASCADE"),
                      nullable=False, index=True)  # fmt: skip
    position = Column(Integer, nullable=False)
    text = Column(Text, nullable=False)  # the user's words
    name = Column(Text, nullable=False)
    status = Column(String(10), nullable=False)  # matched | estimated
    source = Column(String(10), nullable=True)  # dish | usda | recipe
    match_id = Column(String(30), nullable=True)  # D<id> / U<fdc>
    matched_name = Column(Text, nullable=True)
    servings = Column(Float, nullable=True)
    grams = Column(Float, nullable=True)
    calories = Column(Float, nullable=False)
    carbs = Column(Float, nullable=False)
    protein = Column(Float, nullable=False)
    fat = Column(Float, nullable=False)
    ingredients = Column(JSON, nullable=False, default=list)
    assumptions = Column(JSON, nullable=False, default=list)

    entry = relationship("MealEntry", back_populates="items")


class MealLabel(Base):
    """A known meal for a food at a time: training data for meal detection.

    ``source = user``: the user chose or corrected the meal of an entry (one label per
    entry, updated on a new correction). The features are copied, so a label survives
    when its entry is deleted. Synthetic labels stay in their CSV (app/meals/synthetic.py),
    never here: the table holds real data only.
    """

    __tablename__ = "meal_labels"

    id = Column(Integer, primary_key=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
                     nullable=True, index=True)  # fmt: skip
    entry_id = Column(Integer, ForeignKey("meal_entries.id", ondelete="SET NULL"),
                      nullable=True, unique=True)  # fmt: skip
    source = Column(String(10), nullable=False, default="user")
    label = Column(String(10), nullable=False)
    local_date = Column(Date, nullable=False)
    local_hour = Column(Float, nullable=False)
    weekday = Column(Integer, nullable=False)
    kcal = Column(Float, nullable=False)
    food_text = Column(Text, nullable=False)
    country = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    __table_args__ = (
        _one_of("meal_labels", "label", MEALS),
        CheckConstraint("source IN ('user')", name="ck_meal_labels_source"),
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


class DishFamily(Base):
    """A group of dish variants under one generic name (kibbeh, shawarma, ...)."""

    __tablename__ = "dish_families"

    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False, unique=True)
    name_norm = Column(String(255), nullable=True, index=True)


class FamilyDefault(Base):
    """What a generic family name means for users of one country.

    No row for (family, country) = no default: the bot asks which variant.
    ask_first = ask even though a default exists (variants differ a lot in calories).
    The country always comes from the user's choice; rows are data, never code.
    """

    __tablename__ = "family_defaults"

    family_id = Column(Integer, ForeignKey("dish_families.id", ondelete="CASCADE"), nullable=False)
    country = Column(String(100), nullable=False)
    default_dish_id = Column(Integer, ForeignKey("dishes.id", ondelete="SET NULL"), nullable=True)
    ask_first = Column(Boolean, nullable=False, default=False)

    __table_args__ = (PrimaryKeyConstraint("family_id", "country"),)


class DishAlias(Base):
    """Another name for a dish (spelling, Arabizi, Arabic script, English)."""

    __tablename__ = "dish_aliases"

    id = Column(Integer, primary_key=True)
    dish_id = Column(
        Integer, ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alias = Column(String(255), nullable=False)
    alias_norm = Column(String(255), nullable=False, index=True)
    language = Column(String(20), nullable=True)  # en | ar | arabizi | mixed
    # approved: used for matching; pending: waits for admin approval (e.g. from user queries)
    status = Column(String(20), nullable=False, default="approved", index=True)
    # reviewed_csv (data/dish_aliases.csv) | user_query | admin
    source = Column(String(50), nullable=False)
    embedding = Column(Vector(settings.embedding_dimension), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("dish_id", "alias_norm", name="uq_dish_alias"),
        _hnsw_cosine("idx_dish_aliases_embedding"),
        _trgm("idx_dish_aliases_trgm", "alias_norm"),
    )


class USDAAlias(Base):
    """Common name for a USDA food ("tomato" -> 170457 Tomatoes, red, ripe, raw)."""

    __tablename__ = "usda_aliases"

    id = Column(Integer, primary_key=True)
    fdc_id = Column(
        Integer, ForeignKey("usda_foods.fdc_id", ondelete="CASCADE"), nullable=False, index=True
    )
    alias = Column(String(255), nullable=False)
    alias_norm = Column(String(255), nullable=False, index=True)
    language = Column(String(20), nullable=True)
    status = Column(String(20), nullable=False, default="approved", index=True)
    source = Column(String(50), nullable=False)
    embedding = Column(Vector(settings.embedding_dimension), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("fdc_id", "alias_norm", name="uq_usda_alias"),
        _hnsw_cosine("idx_usda_aliases_embedding"),
        _trgm("idx_usda_aliases_trgm", "alias_norm"),
    )


class USDAPortion(Base):
    """A household measure from the USDA JSON (foodPortions): 1 tbsp = 13.5 g."""

    __tablename__ = "usda_portions"

    id = Column(Integer, primary_key=True)
    fdc_id = Column(
        Integer, ForeignKey("usda_foods.fdc_id", ondelete="CASCADE"), nullable=False, index=True
    )
    amount = Column(Float, nullable=True)
    unit = Column(String(100), nullable=True)  # measureUnit.name, None when "undetermined"
    modifier = Column(String(255), nullable=True)  # e.g. "large", "cup, chopped", "tbsp"
    description = Column(String(255), nullable=True)  # portionDescription (Foundation)
    gram_weight = Column(Float, nullable=False)
    sequence = Column(Integer, nullable=True)


class DishPortion(Base):
    """A Lebanese unit for a dish (1 kebbe, 1 man2oushe, 1 kafkir) in grams, with its source."""

    __tablename__ = "dish_portions"

    id = Column(Integer, primary_key=True)
    dish_id = Column(
        Integer, ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    unit = Column(String(100), nullable=False)
    unit_norm = Column(String(100), nullable=False)
    grams = Column(Float, nullable=False)
    source = Column(Text, nullable=False)  # where the value comes from (required)
    notes = Column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("dish_id", "unit_norm", name="uq_dish_portion"),)


class UnitPortion(Base):
    """A generic unit for any dish (1 cup = 240 g, 1 ladle), used when the dish has no row of
    its own in dish_portions. Loaded from the rows of data/dish_portions.csv with dish = *."""

    __tablename__ = "unit_portions"

    id = Column(Integer, primary_key=True)
    unit = Column(String(100), nullable=False)
    unit_norm = Column(String(100), nullable=False, unique=True)
    grams = Column(Float, nullable=False)
    source = Column(Text, nullable=False)
    notes = Column(Text, nullable=True)


class FamilyAlias(Base):
    """Another name for a family's generic dish ("kebbe", "كبة" for kibbeh), from the
    reviewed data/family_aliases.csv. Used to spot a generic name in the user's words."""

    __tablename__ = "family_aliases"

    id = Column(Integer, primary_key=True)
    family_id = Column(
        Integer, ForeignKey("dish_families.id", ondelete="CASCADE"), nullable=False, index=True
    )
    alias = Column(String(255), nullable=False)
    alias_norm = Column(String(255), nullable=False, index=True)

    __table_args__ = (UniqueConstraint("family_id", "alias_norm", name="uq_family_alias"),)


class SelectionLog(Base):
    """How each food in a message was linked: candidates, the choice and why.

    One row per food item. ``method``: shortcut (unique exact/alias hit), family_default,
    family_ask, llm (select call), fallback (no LLM). ``decision``: chosen, not_found,
    ambiguous, ask.
    """

    __tablename__ = "selection_log"

    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    session_id = Column(String(36), nullable=True, index=True)
    message = Column(Text, nullable=False)
    country = Column(String(100), nullable=True)
    item_text = Column(Text, nullable=True)
    item_name = Column(Text, nullable=True)
    method = Column(String(30), nullable=False)
    decision = Column(String(30), nullable=False)
    chosen_key = Column(String(300), nullable=True)
    candidates = Column(JSON, nullable=True)  # [{key, name, score}], best first
    reason = Column(Text, nullable=True)
    provider = Column(String(50), nullable=True)
    model = Column(String(100), nullable=True)


# Keep the normalized columns in sync with the text they come from, whoever writes the
# row (seed, admin panel, chat pipeline).
_NORM_COLUMNS = {
    Dish: ("dish_name", "name_norm"),
    USDAFood: ("description", "description_norm"),
    DishFamily: ("name", "name_norm"),
    DishAlias: ("alias", "alias_norm"),
    USDAAlias: ("alias", "alias_norm"),
    DishPortion: ("unit", "unit_norm"),
    UnitPortion: ("unit", "unit_norm"),
    FamilyAlias: ("alias", "alias_norm"),
}


def _set_norm(source: str, target: str):
    def listener(mapper, connection, obj) -> None:
        value = getattr(obj, source)
        if value is not None:
            setattr(obj, target, normalize(value))

    return listener


for _model, (_src, _dst) in _NORM_COLUMNS.items():
    event.listen(_model, "before_insert", _set_norm(_src, _dst))
    event.listen(_model, "before_update", _set_norm(_src, _dst))

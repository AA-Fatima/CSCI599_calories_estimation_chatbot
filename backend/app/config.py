"""Application configuration."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "nutriarab"
    db_user: str = "postgres"
    db_password: str = "postgres"
    db_echo: bool = False  # log every SQL statement (very noisy: prints full vectors)

    # Seeding
    migration_batch_size: int = 100  # embedding batch size
    # OpenAI
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"

    # DeepSeek (OpenAI-compatible API, used for comparison)
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_base_url: str = "https://api.deepseek.com/v1"

    # LLM call behaviour (shared by all providers)
    llm_provider: str = "openai"  # provider used by the chat pipeline: openai | deepseek
    # v2 = app/matching pipeline; v1 = old services/chat_service.py (kept until the frontend step)
    chat_pipeline: str = "v2"
    llm_temperature: float = 0.0
    llm_timeout_seconds: float = 30.0
    # Our own retries (the SDK's are off): only for timeouts, connection errors, 5xx and
    # rate-limit 429. Quota (429 insufficient_quota), 401/403 and 400 fail at once.
    llm_max_retries: int = 2
    # Live chat only (evaluation runs never fall back): tried after llm_provider fails,
    # if its API key is set. Empty = no fallback.
    llm_fallback_provider: str = "deepseek"
    # Live chat: total LLM time for one message, all providers and retries included;
    # past it the answer comes from the database only.
    llm_message_budget_seconds: float = 45.0
    # A provider that failed with quota / auth errors is skipped for this long.
    llm_down_seconds: float = 300.0

    # Meal detection: a saved classifier (python -m app.meals.evaluate --save PATH).
    # Empty = the time-only rule. Keep empty until there are real user labels: a model
    # trained on the synthetic set only checks the pipeline.
    meal_model_path: str = ""

    # App
    environment: str = "development"
    debug: bool = False
    log_level: str = "INFO"

    # CORS (comma-separated)
    cors_origins: str = "http://localhost:4200"

    # Vector Search / Embeddings
    embedding_model: str = "paraphrase-multilingual-MiniLM-L12-v2"
    embedding_dimension: int = 384
    similarity_threshold: float = 0.5

    # Admin
    admin_password: str = ""

    # Rate Limiting
    rate_limit_per_minute: int = 30

    @property
    def database_url(self) -> str:
        """Get async database URL."""
        return (
            f"postgresql+asyncpg://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse CORS origins from comma-separated string."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        """Check if running in production."""
        return self.environment.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


settings = get_settings()

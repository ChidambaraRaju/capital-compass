"""Application settings loaded from environment variables / .env."""

from functools import lru_cache
import os

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized configuration for Capital Compass v2.

    All secrets and connection strings are loaded from `.env` (never hardcoded).
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM Gateway (TensorZero)
    tensorzero_base_url: str = "http://localhost:3000"
    opencode_go_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None

    # Market & Web Data Providers + Redis TTLs
    finnhub_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    cache_ttl_fundamentals_seconds: int = 21_600  # 6 hours
    cache_ttl_news_seconds: int = 3_600  # 1 hour
    cache_ttl_web_seconds: int = 3_600  # 1 hour

    # Local Infrastructure (PostgreSQL & Redis)
    postgres_user: str = "capital_compass"
    postgres_password: str = "capital_compass"
    postgres_db: str = "capital_compass"
    database_url: str = (
        "postgresql://capital_compass:capital_compass@localhost:5432/capital_compass"
    )
    redis_url: str = "redis://localhost:6379/0"

    # Observability (LangSmith works automatically via env vars)
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "capital-compass-v2"

    @property
    def tensorzero_openai_base_url(self) -> str:
        """Return TensorZero's OpenAI-compatible inference base URL."""
        return f"{self.tensorzero_base_url.rstrip('/')}/openai/v1"

    @property
    def psycopg_database_url(self) -> str:
        """Return a libpq/psycopg-compatible PostgreSQL URI (strips SQLAlchemy '+driver' prefixes)."""
        scheme, sep, rest = self.database_url.partition("://")
        if sep and "+" in scheme and scheme.startswith("postgres"):
            return f"postgresql://{rest}"
        return self.database_url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance and propagate LangSmith env vars if enabled."""
    settings = Settings()
    # LangSmith reads os.environ directly; pydantic-settings does not export .env to os.environ.
    if settings.langsmith_tracing:
        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)
        if settings.langsmith_api_key:
            os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key.get_secret_value())
    return settings

"""Application settings loaded from environment variables / .env."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DataMode = Literal["live", "record", "replay"]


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

    # Market & Web Data Providers, Caching & Snapshots (Phase 2)
    finnhub_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    data_mode: DataMode = "live"
    snapshot_dir: str = "data/snapshots"
    cache_ttl_fundamentals_seconds: int = 21_600  # 6 hours
    cache_ttl_news_seconds: int = 3_600  # 1 hour
    cache_ttl_web_seconds: int = 3_600  # 1 hour

    # Local Infrastructure (PostgreSQL & Redis)
    postgres_user: str = "capital_compass"
    postgres_password: str = "capital_compass"
    postgres_db: str = "capital_compass"
    database_url: str = (
        "postgresql+psycopg://capital_compass:capital_compass@localhost:5432/capital_compass"
    )
    redis_url: str = "redis://localhost:6379/0"

    # Observability (Phase 4)
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "capital-compass-v2"
    logfire_token: SecretStr | None = None

    @property
    def tensorzero_openai_base_url(self) -> str:
        """Return TensorZero's OpenAI-compatible inference base URL."""
        return f"{self.tensorzero_base_url.rstrip('/')}/openai/v1"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()

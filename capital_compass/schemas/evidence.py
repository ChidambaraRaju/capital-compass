"""Evidence Store and data-source health schemas."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints


def normalize_ticker(value: str) -> str:
    """Strip whitespace, uppercase, and reject empty ticker symbols."""
    cleaned = value.strip().upper()
    if not cleaned:
        raise ValueError("Ticker symbol cannot be empty.")
    return cleaned


Ticker = Annotated[str, AfterValidator(normalize_ticker)]
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class EvidenceItem(BaseModel):
    """Single grounded fact stored in the run-scoped Evidence Store."""

    id: NonEmptyStr
    source_type: Literal["fundamentals", "peers", "news", "web"]
    ticker: Ticker
    title: str
    content: str
    metric_key: str | None = None
    numeric_value: float | None = None
    url: str | None = None
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SourceStatus(BaseModel):
    """Health record for a single external data fetch (supports graceful degradation)."""

    source: Literal["yfinance", "finnhub_peers", "finnhub_news", "tavily"]
    ticker: Ticker
    status: Literal["ok", "degraded", "failed"]
    error_message: str | None = None
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

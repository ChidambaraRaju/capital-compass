"""Evidence Store and data-source health schemas."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

SourceType = Literal["fundamentals", "peers", "news", "web"]
SourceName = Literal["yfinance", "finnhub_peers", "finnhub_news", "tavily"]
SourceHealth = Literal["ok", "degraded", "failed"]


def normalize_ticker(value: str) -> str:
    """Strip whitespace and normalize ticker symbols to uppercase."""
    cleaned = value.strip().upper()
    if not cleaned:
        raise ValueError("Ticker symbol cannot be empty.")
    return cleaned


class EvidenceItem(BaseModel):
    """Single atomic fact stored in the run-scoped Evidence Store.

    Agents cite these items by their short ticker-prefixed ``id`` (for example,
    ``FIN-NVDA-PE``, ``PEER-NVDA-MEDIAN-PE``, ``NEWS-NVDA-01``, ``WEB-NVDA-01``)
    instead of copying raw URLs or blobs between nodes.
    """

    id: str = Field(description="Ticker-prefixed unique evidence ID.")
    source_type: SourceType
    ticker: str = Field(description="Normalized uppercase ticker symbol.")
    title: str = Field(description="Short human-readable label for citations.")
    content: str = Field(description="Grounded text snippet or formatted metric.")
    metric_key: str | None = Field(
        default=None,
        description="Machine-readable metric key (e.g., 'pe_ratio') for Layer 1 checks.",
    )
    numeric_value: float | None = Field(
        default=None,
        description="Raw numeric value used by the deterministic Layer 1 verifier.",
    )
    url: str | None = None
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Evidence ID cannot be empty.")
        return cleaned

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)


class SourceStatus(BaseModel):
    """Health record for a single external data fetch.

    Instead of crashing the research pipeline on provider timeouts or rate limits,
    data clients record a ``degraded`` or ``failed`` status so downstream stages
    and the UI can surface clear warnings (or escalate via HITL #2).
    """

    source: SourceName
    ticker: str
    status: SourceHealth
    error_message: str | None = None
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)

"""Stage 5 (Senior Advisor Synthesizer & Final Report) schemas."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, model_validator

from capital_compass.schemas.evidence import NonEmptyStr, SourceStatus, Ticker, normalize_ticker
from capital_compass.schemas.research import ResearchMode
from capital_compass.schemas.verification import VerificationReport


def _normalize_winner(value: str) -> str:
    cleaned = value.strip()
    return "Tie" if cleaned.lower() == "tie" else normalize_ticker(cleaned)


Winner = Annotated[str, AfterValidator(_normalize_winner)]


class CitedPoint(BaseModel):
    """Bullet point in the final report backed by Evidence Store IDs."""

    point: NonEmptyStr
    evidence_ids: list[str] = []


class SingleTickerVerdict(BaseModel):
    """Structured final verdict for Single-Ticker Deep Dive mode."""

    ticker: Ticker
    verdict: Literal["Invest", "Hold", "Avoid"]
    confidence: int = Field(ge=0, le=100)
    time_horizon: str
    executive_summary: str
    key_drivers: list[CitedPoint] = []
    bull_summary: str
    bear_summary: str
    key_risks: list[CitedPoint] = []


class DimensionComparison(BaseModel):
    """Single dimension comparison in Head-to-Head mode."""

    dimension: Literal["Valuation", "Growth", "Momentum", "Risk"]
    winner: Winner
    rationale: str
    evidence_ids: list[str] = []


class HeadToHeadVerdict(BaseModel):
    """Structured final verdict for Head-to-Head Peer Comparison mode."""

    tickers: list[Ticker] = Field(min_length=2, max_length=2)
    winner: Winner
    confidence: int = Field(ge=0, le=100)
    executive_summary: str
    dimension_comparisons: list[DimensionComparison] = []
    investor_fit: dict[Ticker, str] = {}
    cited_rationale: list[CitedPoint] = []

    @model_validator(mode="after")
    def _validate_tickers_and_winner(self) -> "HeadToHeadVerdict":
        if self.tickers[0] == self.tickers[1]:
            raise ValueError("Head-to-head verdict requires 2 distinct tickers.")
        if self.winner != "Tie" and self.winner not in self.tickers:
            raise ValueError(f"Winner '{self.winner}' must be 'Tie' or one of {self.tickers}.")
        return self


class RunTelemetry(BaseModel):
    """Execution metrics surfaced in the UI telemetry pill and eval reports."""

    total_latency_ms: float | None = Field(default=None, ge=0.0)
    retry_count: int = Field(default=0, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    verification_rate: float | None = Field(default=None, ge=0.0, le=1.0)


class FinalReport(BaseModel):
    """Top-level report returned by Stage 5 and persisted to PostgreSQL."""

    mode: ResearchMode
    tickers: list[Ticker]
    single_verdict: SingleTickerVerdict | None = None
    head_to_head_verdict: HeadToHeadVerdict | None = None
    degraded_sources: list[SourceStatus] = []
    warnings: list[str] = []
    verification_summary: VerificationReport | None = None
    telemetry: RunTelemetry = Field(default_factory=RunTelemetry)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _validate_mode_matches_verdict(self) -> "FinalReport":
        if self.mode == "single":
            if len(self.tickers) != 1:
                raise ValueError("Single-ticker report requires exactly 1 ticker.")
            if self.single_verdict is None or self.head_to_head_verdict is not None:
                raise ValueError("Single-ticker report requires single_verdict only.")
        else:
            if len(self.tickers) != 2 or self.tickers[0] == self.tickers[1]:
                raise ValueError("Head-to-head report requires 2 distinct tickers.")
            if self.head_to_head_verdict is None or self.single_verdict is not None:
                raise ValueError("Head-to-head report requires head_to_head_verdict only.")
        return self

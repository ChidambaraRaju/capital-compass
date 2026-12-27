"""Stage 5 (Senior Advisor Synthesizer & Final Report) schemas."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from capital_compass.schemas.evidence import SourceStatus, normalize_ticker
from capital_compass.schemas.research import ResearchMode
from capital_compass.schemas.verification import VerificationReport

VerdictAction = Literal["Invest", "Hold", "Avoid"]
ComparisonDimension = Literal["Valuation", "Growth", "Momentum", "Risk"]


class CitedPoint(BaseModel):
    """Bullet point in the final report backed by Evidence Store IDs."""

    point: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class SingleTickerVerdict(BaseModel):
    """Structured final verdict for Single-Ticker Deep Dive mode."""

    ticker: str
    verdict: VerdictAction
    confidence: int = Field(ge=0, le=100)
    time_horizon: str = Field(description="Recommended investment horizon, e.g., '12-18 months'.")
    executive_summary: str
    key_drivers: list[CitedPoint] = Field(default_factory=list)
    bull_summary: str
    bear_summary: str
    key_risks: list[CitedPoint] = Field(default_factory=list)

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)


class DimensionComparison(BaseModel):
    """Single dimension comparison in Head-to-Head mode."""

    dimension: ComparisonDimension
    winner: str = Field(description="Winning ticker symbol or 'Tie'.")
    rationale: str
    evidence_ids: list[str] = Field(default_factory=list)

    @field_validator("winner")
    @classmethod
    def _normalize_winner(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned.lower() == "tie":
            return "Tie"
        return normalize_ticker(cleaned)


class HeadToHeadVerdict(BaseModel):
    """Structured final verdict for Head-to-Head Peer Comparison mode."""

    tickers: list[str] = Field(min_length=2, max_length=2)
    winner: str = Field(description="Winning ticker symbol or 'Tie'.")
    confidence: int = Field(ge=0, le=100)
    executive_summary: str
    dimension_comparisons: list[DimensionComparison] = Field(default_factory=list)
    investor_fit: dict[str, str] = Field(
        default_factory=dict,
        description="Investor-profile fit note keyed by ticker symbol.",
    )
    cited_rationale: list[CitedPoint] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_tickers_and_winner(self) -> "HeadToHeadVerdict":
        self.tickers = [normalize_ticker(t) for t in self.tickers]
        if self.tickers[0] == self.tickers[1]:
            raise ValueError("Head-to-head verdict requires 2 distinct tickers.")

        cleaned_winner = self.winner.strip()
        if cleaned_winner.lower() == "tie":
            self.winner = "Tie"
        else:
            self.winner = normalize_ticker(cleaned_winner)
            if self.winner not in self.tickers:
                raise ValueError(
                    f"Winner '{self.winner}' must be 'Tie' or one of {self.tickers}."
                )

        self.investor_fit = {
            normalize_ticker(k): v for k, v in self.investor_fit.items()
        }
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
    tickers: list[str]
    single_verdict: SingleTickerVerdict | None = None
    head_to_head_verdict: HeadToHeadVerdict | None = None
    degraded_sources: list[SourceStatus] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    verification_summary: VerificationReport | None = None
    telemetry: RunTelemetry = Field(default_factory=RunTelemetry)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _validate_mode_matches_verdict(self) -> "FinalReport":
        self.tickers = [normalize_ticker(t) for t in self.tickers]

        if self.mode == "single":
            if len(self.tickers) != 1:
                raise ValueError("Single-ticker report requires exactly 1 ticker.")
            if self.single_verdict is None or self.head_to_head_verdict is not None:
                raise ValueError(
                    "Single-ticker report must include single_verdict and omit head_to_head_verdict."
                )
        else:
            if len(self.tickers) != 2 or self.tickers[0] == self.tickers[1]:
                raise ValueError("Head-to-head report requires 2 distinct tickers.")
            if self.head_to_head_verdict is None or self.single_verdict is not None:
                raise ValueError(
                    "Head-to-head report must include head_to_head_verdict and omit single_verdict."
                )
        return self

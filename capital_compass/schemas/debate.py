"""Stage 3 (Adversarial Debate) schemas."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from capital_compass.schemas.evidence import normalize_ticker

DebateSide = Literal["bull", "bear", "ticker_a_advocate", "ticker_b_advocate"]


class NumericClaim(BaseModel):
    """Explicit numerical assertion linked to an Evidence Store metric.

    Stage 4 (Layer 1 deterministic Python verifier) checks ``claimed_value``
    against ``evidence_store[evidence_id].numeric_value`` within a strict
    tolerance at zero LLM cost.
    """

    evidence_id: str = Field(description="Evidence Store ID backing this figure.")
    metric_key: str = Field(description="Metric name, e.g., 'pe_ratio' or 'gross_margin'.")
    claimed_value: float = Field(description="Numeric value cited in the argument.")

    @field_validator("evidence_id", "metric_key")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty.")
        return cleaned


class Claim(BaseModel):
    """Single grounded claim inside an adversarial debate argument."""

    statement: str = Field(min_length=1)
    evidence_ids: list[str] = Field(
        min_length=1,
        description="At least one Evidence Store ID supporting this claim.",
    )
    numeric_claims: list[NumericClaim] = Field(
        default_factory=list,
        description="Structured numeric assertions checked deterministically in Layer 1.",
    )


class DebateArgument(BaseModel):
    """Output of a Bull, Bear, or Head-to-Head Advocate agent."""

    side: DebateSide
    ticker: str = Field(description="Primary ticker championed (or critiqued for Bear).")
    thesis: str = Field(min_length=1)
    claims: list[Claim] = Field(min_length=1)
    key_risks: list[str] = Field(default_factory=list)

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)

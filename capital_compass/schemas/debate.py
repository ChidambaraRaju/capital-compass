"""Stage 3 (Adversarial Debate) schemas."""

from typing import Literal

from pydantic import BaseModel, Field

from capital_compass.schemas.evidence import NonEmptyStr, Ticker

DebateSide = Literal["bull", "bear", "ticker_a_advocate", "ticker_b_advocate"]


class NumericClaim(BaseModel):
    """Numerical assertion checked deterministically against EvidenceItem.numeric_value."""

    evidence_id: NonEmptyStr
    metric_key: NonEmptyStr
    claimed_value: float


class Claim(BaseModel):
    """Single grounded claim inside an adversarial debate argument."""

    statement: NonEmptyStr
    evidence_ids: list[NonEmptyStr] = Field(min_length=1)
    numeric_claims: list[NumericClaim] = []


class DebateArgument(BaseModel):
    """Output of a Bull, Bear, or Head-to-Head Advocate agent."""

    side: DebateSide
    ticker: Ticker
    thesis: NonEmptyStr
    claims: list[Claim] = Field(min_length=1)
    key_risks: list[str] = []

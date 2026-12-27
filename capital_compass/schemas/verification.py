"""Stage 4 (Two-Layer Fact-Checker & HITL #2 Escalation) schemas."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from capital_compass.schemas.debate import DebateSide

VerificationLayer = Literal["layer1_id", "layer1_numeric", "layer2_llm"]
IssueSeverity = Literal["error", "warning"]


class VerificationIssue(BaseModel):
    """Specific grounding or numerical error flagged on a debate claim."""

    side: DebateSide
    claim_index: int = Field(ge=0, description="Zero-based index into DebateArgument.claims.")
    layer: VerificationLayer
    severity: IssueSeverity = "error"
    message: str = Field(min_length=1)
    evidence_id: str | None = None
    claimed_value: float | None = None
    expected_value: float | None = None


class VerificationReport(BaseModel):
    """Combined output of Layer 1 (deterministic Python) and Layer 2 (LLM Judge)."""

    passed: bool
    total_claims: int = Field(ge=0)
    verified_claims: int = Field(ge=0)
    verification_rate: float = Field(ge=0.0, le=1.0)
    failing_sides: list[DebateSide] = Field(
        default_factory=list,
        description="Debate sides that must be re-run in a targeted retry.",
    )
    issues: list[VerificationIssue] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_counts(self) -> "VerificationReport":
        if self.verified_claims > self.total_claims:
            raise ValueError("verified_claims cannot exceed total_claims.")
        return self


class HITLEscalationDecision(BaseModel):
    """User resume payload returned from HITL #2 (Exception Escalation interrupt)."""

    action: Literal["proceed_with_warning", "drop_unverified", "cancel"]
    user_note: str | None = None

"""Stage 4 Two-Layer Verification helpers (Layer 1 Python ID check + Layer 2 LLM judge)."""

from typing import Any

from pydantic import BaseModel, Field

from capital_compass.prompts import FACT_CHECKER_SYSTEM_PROMPT, build_fact_checker_user_prompt
from capital_compass.schemas import (
    DebateArgument,
    DebateSide,
    EvidenceItem,
    VerificationIssue,
    VerificationReport,
)

_SIDE_ORDER: tuple[DebateSide, DebateSide] = ("bull", "bear")


class Layer2ClaimIssue(BaseModel):
    """Single grounding issue returned by the Layer 2 LLM judge."""

    side: DebateSide
    claim_index: int = Field(ge=0)
    message: str
    evidence_id: str | None = None


class Layer2JudgeOutput(BaseModel):
    """Structured output returned by the Stage 4 Layer 2 LLM judge."""

    issues: list[Layer2ClaimIssue] = Field(default_factory=list)


def verify_layer1_citations(
    debate_arguments: dict[DebateSide, DebateArgument],
    evidence_store: dict[str, EvidenceItem],
) -> list[VerificationIssue]:
    """Layer 1 (deterministic Python, 0 LLM cost): verify every cited Evidence ID exists."""
    issues: list[VerificationIssue] = []

    for side in _SIDE_ORDER:
        arg = debate_arguments.get(side)
        if arg is None:
            continue
        for claim_index, claim in enumerate(arg.claims):
            if not claim.evidence_ids:
                issues.append(
                    VerificationIssue(
                        side=side,
                        claim_index=claim_index,
                        layer="layer1_id",
                        message="Claim must cite at least one Evidence ID.",
                    )
                )
                continue
            for eid in claim.evidence_ids:
                if eid not in evidence_store:
                    issues.append(
                        VerificationIssue(
                            side=side,
                            claim_index=claim_index,
                            layer="layer1_id",
                            message=f"Cited evidence ID '{eid}' does not exist in the Evidence Store.",
                            evidence_id=eid,
                        )
                    )

    return issues


async def verify_layer2_grounding(
    debate_arguments: dict[DebateSide, DebateArgument],
    evidence_store: dict[str, EvidenceItem],
    *,
    llm: Any,
) -> list[VerificationIssue]:
    """Layer 2 (LLM Judge): audit each claim's facts, numbers, and framing against cited cards."""
    if not any(arg.claims for arg in debate_arguments.values()):
        return []

    user_prompt = build_fact_checker_user_prompt(
        debate_arguments=debate_arguments,
        evidence_store=evidence_store,
    )
    raw = await llm.with_structured_output(Layer2JudgeOutput).ainvoke(
        [("system", FACT_CHECKER_SYSTEM_PROMPT), ("user", user_prompt)]
    )
    parsed = raw if isinstance(raw, Layer2JudgeOutput) else Layer2JudgeOutput.model_validate(raw)

    issues: list[VerificationIssue] = []
    for item in parsed.issues:
        arg = debate_arguments.get(item.side)
        if arg is None or item.claim_index >= len(arg.claims):
            continue
        issues.append(
            VerificationIssue(
                side=item.side,
                claim_index=item.claim_index,
                layer="layer2_llm",
                message=item.message.strip(),
                evidence_id=item.evidence_id,
            )
        )
    return issues


def build_verification_report(
    debate_arguments: dict[DebateSide, DebateArgument],
    issues: list[VerificationIssue],
) -> VerificationReport:
    """Aggregate Layer 1 and Layer 2 issues into a VerificationReport scorecard."""
    total_claims = sum(len(arg.claims) for arg in debate_arguments.values())

    error_issues = [
        issue
        for issue in issues
        if issue.severity == "error"
        and issue.side in debate_arguments
        and issue.claim_index < len(debate_arguments[issue.side].claims)
    ]
    failed_claim_keys = {(issue.side, issue.claim_index) for issue in error_issues}
    verified_claims = max(0, total_claims - len(failed_claim_keys))
    verification_rate = round(verified_claims / total_claims, 4) if total_claims > 0 else 1.0

    failing_sides: list[DebateSide] = [
        side for side in _SIDE_ORDER if any(issue.side == side for issue in error_issues)
    ]

    return VerificationReport(
        passed=len(failing_sides) == 0,
        total_claims=total_claims,
        verified_claims=verified_claims,
        verification_rate=verification_rate,
        failing_sides=failing_sides,
        issues=issues,
    )


def drop_unverified_claims(
    debate_arguments: dict[DebateSide, DebateArgument],
    issues: list[VerificationIssue],
    *,
    max_retries: int = 2,
) -> tuple[dict[DebateSide, DebateArgument], list[str]]:
    """Drop claims that still fail at the retry cap and return human-readable warnings."""
    cleaned: dict[DebateSide, DebateArgument] = {}
    warnings: list[str] = []

    for side in _SIDE_ORDER:
        arg = debate_arguments.get(side)
        if arg is None:
            continue
        bad_indices = {
            issue.claim_index
            for issue in issues
            if issue.side == side and issue.severity == "error"
        }
        if not bad_indices:
            cleaned[side] = arg
            continue

        kept_claims = [claim for idx, claim in enumerate(arg.claims) if idx not in bad_indices]
        dropped_count = len(arg.claims) - len(kept_claims)
        reasons = "; ".join(
            f"Claim #{issue.claim_index}: {issue.message}"
            for issue in issues
            if issue.side == side and issue.severity == "error"
        )
        cleaned[side] = arg.model_copy(update={"claims": kept_claims})
        warnings.append(
            f"Dropped {dropped_count} unverified {side} claim(s) after {max_retries} "
            f"fact-check retries ({reasons})."
        )

    return cleaned, warnings

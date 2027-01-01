"""LangGraph state schema and parallel-safe reducers for Capital Compass v2."""

import operator
from typing import Annotated, TypeVar

from typing_extensions import TypedDict

from capital_compass.schemas import (
    DebateArgument,
    DebateSide,
    EvidenceItem,
    FinalReport,
    FundamentalsData,
    ResearchBrief,
    ResearchPlan,
    SourceStatus,
    VerificationReport,
)

K = TypeVar("K")
V = TypeVar("V")


def merge_dicts(left: dict[K, V] | None, right: dict[K, V] | None) -> dict[K, V]:
    """Parallel-safe reducer that merges two dicts without mutating either input.

    Used by LangGraph whenever concurrent branches write to the same dict channel:
    - Stage 2 parallel nodes merge their Evidence Store cards into `evidence_store`.
    - Stage 3 parallel Bull/Bear nodes (and Stage 4 targeted retries) merge into `debate_arguments`.
    """
    merged: dict[K, V] = {}
    if left:
        merged.update(left)
    if right:
        merged.update(right)
    return merged


class ResearchState(TypedDict, total=False):
    """Shared state passed across all 5 stages of the LangGraph workflow."""

    # --- Run inputs & control flags ---
    ticker: str
    custom_question: str | None
    auto_approve: bool
    cancelled: bool

    # --- Stage 1: Planner & HITL Plan Approval ---
    plan: ResearchPlan | None

    # --- Stage 2: Parallel Research outputs ---
    evidence_store: Annotated[dict[str, EvidenceItem], merge_dicts]
    fundamentals_data: FundamentalsData | None
    fundamentals_brief: ResearchBrief | None
    news_brief: ResearchBrief | None
    web_brief: ResearchBrief | None
    degraded_sources: Annotated[list[SourceStatus], operator.add]

    # --- Stage 3: Adversarial Debate (Bull vs Bear) ---
    debate_arguments: Annotated[dict[DebateSide, DebateArgument], merge_dicts]

    # --- Stage 4: Two-Layer Fact-Checker & Targeted Retry ---
    retry_count: int
    verification_report: VerificationReport | None
    warnings: Annotated[list[str], operator.add]

    # --- Stage 5: Senior Advisor Synthesizer ---
    final_report: FinalReport | None

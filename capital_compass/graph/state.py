"""LangGraph state schemas and parallel-safe reducers for Capital Compass v2."""

import operator
from typing import Annotated, TypeVar

from typing_extensions import TypedDict

from capital_compass.schemas import (
    DebateArgument,
    DebateSide,
    EvidenceItem,
    FinalReport,
    FundamentalsData,
    HITLEscalationDecision,
    ResearchBrief,
    ResearchMode,
    ResearchPlan,
    SourceStatus,
    VerificationIssue,
    VerificationReport,
)

K = TypeVar("K")
V = TypeVar("V")


def merge_dicts(left: dict[K, V] | None, right: dict[K, V] | None) -> dict[K, V]:
    """Parallel-safe reducer that merges two dicts without mutating either input.

    Used by LangGraph whenever concurrent branches write to the same dict channel:
    - Stage 2 fan-out merges ticker-prefixed EvidenceItems and per-ticker briefs.
    - Stage 3 fan-out merges Bull/Bear (or Advocate A/B) arguments, and targeted
      retries from Stage 4 overwrite only the failing side's entry.
    """
    merged: dict[K, V] = {}
    if left:
        merged.update(left)
    if right:
        merged.update(right)
    return merged


class ResearchState(TypedDict, total=False):
    """Shared state passed across all 5 stages of the LangGraph workflow.

    Scalar keys use LangGraph's default last-write-wins behavior; dict/list keys
    written by concurrent `Send()` branches declare explicit reducers.
    """

    # --- Run inputs & control flags ---
    mode: ResearchMode
    tickers: list[str]
    custom_question: str | None
    auto_approve: bool
    cancelled: bool

    # --- Stage 1: Planner & HITL #1 ---
    plan: ResearchPlan | None

    # --- Stage 2: Parallel Research outputs (keyed by ticker or Evidence ID) ---
    evidence_store: Annotated[dict[str, EvidenceItem], merge_dicts]
    fundamentals_data: Annotated[dict[str, FundamentalsData], merge_dicts]
    fundamentals_briefs: Annotated[dict[str, ResearchBrief], merge_dicts]
    news_briefs: Annotated[dict[str, ResearchBrief], merge_dicts]
    web_briefs: Annotated[dict[str, ResearchBrief], merge_dicts]
    degraded_sources: Annotated[list[SourceStatus], operator.add]

    # --- Stage 3: Adversarial Debate (keyed by DebateSide) ---
    debate_arguments: Annotated[dict[DebateSide, DebateArgument], merge_dicts]

    # --- Stage 4: Two-Layer Fact-Checker, Retry Loop & HITL #2 ---
    retry_count: int
    verification_report: VerificationReport | None
    escalation_decision: HITLEscalationDecision | None
    warnings: Annotated[list[str], operator.add]

    # --- Stage 5: Senior Advisor Synthesizer ---
    final_report: FinalReport | None


class ResearchTaskState(TypedDict, total=False):
    """Private input passed to each Stage 2 worker via LangGraph `Send()`."""

    ticker: str
    peers: list[str]
    focus_areas: list[str]
    custom_question: str | None
    mode: ResearchMode


class DebateTaskState(TypedDict, total=False):
    """Private input passed to each Stage 3 debate worker via LangGraph `Send()`."""

    side: DebateSide
    ticker: str
    opponent_ticker: str | None
    mode: ResearchMode
    plan: ResearchPlan
    fundamentals_briefs: dict[str, ResearchBrief]
    news_briefs: dict[str, ResearchBrief]
    web_briefs: dict[str, ResearchBrief]
    evidence_store: dict[str, EvidenceItem]
    feedback: list[VerificationIssue]
    previous_argument: DebateArgument | None

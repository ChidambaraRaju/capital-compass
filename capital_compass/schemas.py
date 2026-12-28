"""Pydantic data models shared across Capital Compass v2 (Stages 1-5)."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

ResearchMode = Literal["single", "compare"]
DebateSide = Literal["bull", "bear", "ticker_a_advocate", "ticker_b_advocate"]


def normalize_ticker(symbol: str) -> str:
    """Return an uppercase, whitespace-stripped ticker symbol."""
    cleaned = symbol.strip().upper()
    if not cleaned:
        raise ValueError("Ticker symbol cannot be empty.")
    return cleaned


# --- Evidence Store & Data Source Health ---


class EvidenceItem(BaseModel):
    """Single grounded fact stored in the run-scoped Evidence Store."""

    id: str
    source_type: Literal["fundamentals", "peers", "news", "web"]
    ticker: str
    title: str
    content: str
    metric_key: str | None = None
    numeric_value: float | None = None
    url: str | None = None
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SourceStatus(BaseModel):
    """Health record for an external data fetch (supports graceful degradation)."""

    source: Literal["yfinance", "finnhub_peers", "finnhub_news", "tavily"]
    ticker: str
    status: Literal["ok", "degraded", "failed"]
    error_message: str | None = None


# --- Stage 1: Planner & HITL #1 ---


class ResearchPlan(BaseModel):
    """Execution plan built by the Planner and reviewed in HITL #1."""

    mode: ResearchMode
    tickers: list[str]
    peers_by_ticker: dict[str, list[str]] = {}
    focus_areas: list[str] = []
    custom_question: str | None = None


class HITLPlanDecision(BaseModel):
    """User payload returned when resuming HITL #1 (Plan Approval)."""

    action: Literal["approve", "edit", "cancel"] = "approve"
    peers_by_ticker: dict[str, list[str]] | None = None
    custom_question: str | None = None


# --- Stage 2: Raw Market Data & Research Briefs ---


class PricePoint(BaseModel):
    """Single daily OHLCV bar for the 1-year price chart."""

    date: str  # YYYY-MM-DD
    open: float
    high: float
    low: float
    close: float
    volume: int = Field(ge=0)


class FundamentalsMetrics(BaseModel):
    """Core quantitative metrics from yfinance (ratios as decimals, e.g. 0.25 = 25%)."""

    ticker: str
    company_name: str | None = None
    sector: str | None = None
    industry: str | None = None
    currency: str = "USD"
    current_price: float | None = None
    market_cap: float | None = None
    pe_ratio: float | None = None
    forward_pe: float | None = None
    revenue_growth_yoy: float | None = None
    gross_margin: float | None = None
    operating_margin: float | None = None
    return_on_equity: float | None = None
    debt_to_equity: float | None = None
    free_cash_flow: float | None = None


class FundamentalsData(BaseModel):
    """Complete deterministic fundamentals bundle for one ticker."""

    ticker: str
    metrics: FundamentalsMetrics
    peers: list[FundamentalsMetrics] = []
    peer_medians: dict[str, float] = {}
    price_history_1y: list[PricePoint] = []
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class NewsArticle(BaseModel):
    """Single company news article fetched from Finnhub."""

    ticker: str
    headline: str
    summary: str = ""
    source: str = ""
    url: str
    published_at: datetime


class WebSearchResult(BaseModel):
    """Single web snippet returned by Tavily."""

    query: str
    title: str
    url: str
    content: str
    score: float | None = None
    published_at: datetime | None = None


class ResearchBrief(BaseModel):
    """Compact synthesis produced by each Stage 2 specialist (fundamentals, news, web)."""

    ticker: str
    area: Literal["fundamentals", "news", "web"]
    summary: str
    key_points: list[str] = []
    risks: list[str] = []
    evidence_ids: list[str] = []
    sentiment_score: float | None = Field(default=None, ge=-1.0, le=1.0)


# --- Stage 3: Adversarial Debate ---


class NumericClaim(BaseModel):
    """Numeric value checked deterministically against EvidenceItem.numeric_value."""

    evidence_id: str
    claimed_value: float


class Claim(BaseModel):
    """Single evidence-backed claim inside an adversarial debate argument."""

    statement: str
    evidence_ids: list[str] = Field(min_length=1)
    numeric_claims: list[NumericClaim] = []


class DebateArgument(BaseModel):
    """Output of a Bull, Bear, or Head-to-Head Advocate agent."""

    side: DebateSide
    ticker: str
    thesis: str
    claims: list[Claim] = Field(min_length=1)
    key_risks: list[str] = []


# --- Stage 4: Two-Layer Fact-Checker & HITL #2 ---


class VerificationIssue(BaseModel):
    """Specific grounding or numerical issue flagged on a debate claim."""

    side: DebateSide
    claim_index: int = Field(ge=0)
    layer: Literal["layer1_id", "layer1_numeric", "layer2_llm"]
    severity: Literal["error", "warning"] = "error"
    message: str
    evidence_id: str | None = None
    claimed_value: float | None = None
    expected_value: float | None = None


class VerificationReport(BaseModel):
    """Combined output of Layer 1 (Python checks) and Layer 2 (LLM judge)."""

    passed: bool
    total_claims: int = Field(ge=0)
    verified_claims: int = Field(ge=0)
    verification_rate: float = Field(ge=0.0, le=1.0)
    failing_sides: list[DebateSide] = []
    issues: list[VerificationIssue] = []


class HITLEscalationDecision(BaseModel):
    """User payload returned when resuming HITL #2 (Exception Escalation)."""

    action: Literal["proceed_with_warning", "drop_unverified", "cancel"]
    user_note: str | None = None


# --- Stage 5: Senior Advisor Synthesizer & Final Report ---


class SingleTickerVerdict(BaseModel):
    """Final verdict for Single-Ticker Deep Dive mode."""

    ticker: str
    verdict: Literal["Invest", "Hold", "Avoid"]
    confidence: int = Field(ge=0, le=100)
    time_horizon: str
    executive_summary: str
    key_drivers: list[str] = []
    bull_summary: str
    bear_summary: str
    key_risks: list[str] = []
    evidence_ids: list[str] = []


class DimensionComparison(BaseModel):
    """Single dimension comparison in Head-to-Head mode."""

    dimension: Literal["Valuation", "Growth", "Momentum", "Risk"]
    winner: str  # Ticker symbol or "Tie"
    rationale: str
    evidence_ids: list[str] = []


class HeadToHeadVerdict(BaseModel):
    """Final verdict for Head-to-Head Peer Comparison mode."""

    tickers: list[str]
    winner: str  # Ticker symbol or "Tie"
    confidence: int = Field(ge=0, le=100)
    executive_summary: str
    dimension_comparisons: list[DimensionComparison] = []
    investor_fit: dict[str, str] = {}
    evidence_ids: list[str] = []


class FinalReport(BaseModel):
    """Top-level report returned by Stage 5 and persisted to PostgreSQL."""

    mode: ResearchMode
    tickers: list[str]
    single_verdict: SingleTickerVerdict | None = None
    head_to_head_verdict: HeadToHeadVerdict | None = None
    degraded_sources: list[SourceStatus] = []
    warnings: list[str] = []
    verification_summary: VerificationReport | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

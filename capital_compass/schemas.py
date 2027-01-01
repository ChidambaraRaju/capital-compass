"""Pydantic data models shared across Capital Compass v2 (Single-Ticker, Stages 1-5)."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

DebateSide = Literal["bull", "bear"]


def normalize_ticker(symbol: str) -> str:
    """Return an uppercase, whitespace-stripped ticker symbol."""
    cleaned = symbol.strip().upper()
    if not cleaned:
        raise ValueError("Ticker symbol cannot be empty.")
    return cleaned


# --- Evidence Store & Data Source Health ---


class EvidenceItem(BaseModel):
    """Single grounded fact stored in the run-scoped Evidence Store."""

    id: str = Field(description="Unique ID, e.g. 'FIN-NVDA-PE', 'NEWS-NVDA-01', or 'WEB-NVDA-01'.")
    source_type: Literal["fundamentals", "peers", "news", "web"]
    ticker: str
    title: str
    content: str = Field(description="Formatted fact text shown to agents in prompts.")
    metric_key: str | None = None
    numeric_value: float | None = Field(
        default=None, description="Exact raw float used by Stage 4 Layer 1 numeric verification."
    )
    url: str | None = None
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SourceStatus(BaseModel):
    """Health record for an external data fetch (supports graceful degradation)."""

    source: Literal["yfinance", "finnhub_peers", "finnhub_news", "tavily"]
    ticker: str
    status: Literal["ok", "degraded", "failed"]
    error_message: str | None = None


# --- Stage 1: Planner & HITL Plan Approval ---


class ResearchPlan(BaseModel):
    """Execution plan built by the Planner and reviewed in HITL Plan Approval."""

    ticker: str
    peers: list[str] = Field(default_factory=list, description="Suggested sector peer tickers.")
    focus_areas: list[str] = Field(default_factory=list, description="Key research themes.")
    custom_question: str | None = Field(
        default=None, description="Optional user question added during HITL approval."
    )


class HITLPlanDecision(BaseModel):
    """User payload returned when resuming HITL Plan Approval."""

    action: Literal["approve", "edit", "cancel"] = "approve"
    peers: list[str] | None = Field(
        default=None, description="Updated peer list when action is 'edit'."
    )
    custom_question: str | None = None


# --- Stage 2: Raw Market Data & Specialist Briefs ---


class PricePoint(BaseModel):
    """Single daily OHLCV bar for the 1-year price chart."""

    date: str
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
    """Complete deterministic fundamentals bundle for the target stock and its peers."""

    ticker: str
    metrics: FundamentalsMetrics
    peers: list[FundamentalsMetrics] = Field(default_factory=list)
    peer_medians: dict[str, float] = Field(default_factory=dict)
    price_history_1y: list[PricePoint] = Field(default_factory=list)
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
    key_points: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    sentiment_score: float | None = Field(default=None, ge=-1.0, le=1.0)


# --- Stage 3: Adversarial Debate (Bull vs Bear) ---


class NumericClaim(BaseModel):
    """Numeric value checked deterministically against EvidenceItem.numeric_value."""

    evidence_id: str
    claimed_value: float


class Claim(BaseModel):
    """Single evidence-backed claim inside a Bull or Bear argument."""

    statement: str
    evidence_ids: list[str] = Field(min_length=1)
    numeric_claims: list[NumericClaim] = Field(default_factory=list)


class DebateArgument(BaseModel):
    """Output of the Bull or Bear analyst."""

    side: DebateSide
    ticker: str
    thesis: str
    claims: list[Claim] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


# --- Stage 4: Two-Layer Fact-Checker ---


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
    failing_sides: list[DebateSide] = Field(default_factory=list)
    issues: list[VerificationIssue] = Field(default_factory=list)


# --- Stage 5: Senior Advisor Final Report ---


class FinalReport(BaseModel):
    """Decision-ready Single-Ticker research memo returned by Stage 5."""

    ticker: str
    verdict: Literal["Invest", "Hold", "Avoid"]
    confidence: int = Field(ge=0, le=100)
    time_horizon: str
    executive_summary: str
    key_drivers: list[str] = Field(default_factory=list)
    bull_summary: str
    bear_summary: str
    key_risks: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    degraded_sources: list[SourceStatus] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    verification_summary: VerificationReport | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

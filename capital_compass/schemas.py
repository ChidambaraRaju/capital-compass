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

    id: str = Field(description="Unique ticker-prefixed ID, e.g. 'FIN-NVDA-PE' or 'NEWS-NVDA-01'.")
    source_type: Literal["fundamentals", "peers", "news", "web"] = Field(
        description="Origin category of this fact."
    )
    ticker: str = Field(description="Uppercase stock ticker this fact belongs to.")
    title: str = Field(description="Short human-readable label or headline.")
    content: str = Field(description="Formatted fact text shown to agents in prompts.")
    metric_key: str | None = Field(
        default=None, description="Metric field name (e.g. 'pe_ratio') for quantitative facts."
    )
    numeric_value: float | None = Field(
        default=None, description="Exact raw float used by Stage 4 Layer 1 numeric verification."
    )
    url: str | None = Field(default=None, description="Source article or webpage URL, if available.")
    published_at: datetime | None = Field(
        default=None, description="Original publication timestamp for news/web sources."
    )
    fetched_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="UTC timestamp when this fact was fetched.",
    )


class SourceStatus(BaseModel):
    """Health record for an external data fetch (supports graceful degradation)."""

    source: Literal["yfinance", "finnhub_peers", "finnhub_news", "tavily"] = Field(
        description="External data provider that was called."
    )
    ticker: str = Field(description="Uppercase stock ticker that was queried.")
    status: Literal["ok", "degraded", "failed"] = Field(
        description="'ok' if full data loaded, 'degraded' if partial/fallback, 'failed' if unavailable."
    )
    error_message: str | None = Field(
        default=None, description="Failure or degradation details when status is not 'ok'."
    )


# --- Stage 1: Planner & HITL #1 ---


class ResearchPlan(BaseModel):
    """Execution plan built by the Planner and reviewed in HITL #1."""

    mode: ResearchMode = Field(description="'single' for deep dive or 'compare' for head-to-head.")
    tickers: list[str] = Field(description="1 ticker in single mode, or 2 tickers in compare mode.")
    peers_by_ticker: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Suggested sector peer tickers per target stock, e.g. {'NVDA': ['AMD', 'AVGO']}.",
    )
    focus_areas: list[str] = Field(
        default_factory=list, description="Key research themes identified by the Planner."
    )
    custom_question: str | None = Field(
        default=None, description="Optional user-provided question added during HITL #1."
    )


class HITLPlanDecision(BaseModel):
    """User payload returned when resuming HITL #1 (Plan Approval)."""

    action: Literal["approve", "edit", "cancel"] = Field(
        default="approve", description="Whether to approve the plan, apply edits, or cancel the run."
    )
    peers_by_ticker: dict[str, list[str]] | None = Field(
        default=None, description="Updated peer list per ticker when action is 'edit'."
    )
    custom_question: str | None = Field(
        default=None, description="Optional custom focus question supplied by the user."
    )


# --- Stage 2: Raw Market Data & Research Briefs ---


class PricePoint(BaseModel):
    """Single daily OHLCV bar for the 1-year price chart."""

    date: str = Field(description="Trading date in YYYY-MM-DD format.")
    open: float = Field(description="Opening price for the trading day.")
    high: float = Field(description="Intraday high price.")
    low: float = Field(description="Intraday low price.")
    close: float = Field(description="Closing price for the trading day.")
    volume: int = Field(ge=0, description="Total shares traded that day.")


class FundamentalsMetrics(BaseModel):
    """Core quantitative metrics from yfinance (ratios as decimals, e.g. 0.25 = 25%)."""

    ticker: str = Field(description="Uppercase stock ticker symbol.")
    company_name: str | None = Field(default=None, description="Company display name.")
    sector: str | None = Field(default=None, description="GICS sector, e.g. 'Technology'.")
    industry: str | None = Field(default=None, description="Industry subgroup, e.g. 'Semiconductors'.")
    currency: str = Field(default="USD", description="Reporting currency code.")
    current_price: float | None = Field(default=None, description="Latest share price.")
    market_cap: float | None = Field(default=None, description="Total market capitalization.")
    pe_ratio: float | None = Field(default=None, description="Trailing 12-month price-to-earnings ratio.")
    forward_pe: float | None = Field(default=None, description="Forward consensus price-to-earnings ratio.")
    revenue_growth_yoy: float | None = Field(
        default=None, description="Year-over-year revenue growth as a decimal (0.25 = 25%)."
    )
    gross_margin: float | None = Field(
        default=None, description="Gross profit margin as a decimal (0.73 = 73%)."
    )
    operating_margin: float | None = Field(
        default=None, description="Operating margin as a decimal (0.60 = 60%)."
    )
    return_on_equity: float | None = Field(
        default=None, description="Return on equity (ROE) as a decimal."
    )
    debt_to_equity: float | None = Field(default=None, description="Total debt-to-equity ratio.")
    free_cash_flow: float | None = Field(default=None, description="Trailing free cash flow.")


class FundamentalsData(BaseModel):
    """Complete deterministic fundamentals bundle for one ticker."""

    ticker: str = Field(description="Uppercase target stock ticker.")
    metrics: FundamentalsMetrics = Field(description="Core financial metrics for the target stock.")
    peers: list[FundamentalsMetrics] = Field(
        default_factory=list, description="Fetched financial metrics for each sector peer."
    )
    peer_medians: dict[str, float] = Field(
        default_factory=dict,
        description="Python-computed median across peers per metric key (e.g. {'pe_ratio': 35.0}).",
    )
    price_history_1y: list[PricePoint] = Field(
        default_factory=list, description="Daily OHLCV price bars covering roughly the past 1 year."
    )
    fetched_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="UTC timestamp when this fundamentals bundle was fetched.",
    )


class NewsArticle(BaseModel):
    """Single company news article fetched from Finnhub."""

    ticker: str = Field(description="Uppercase stock ticker associated with this article.")
    headline: str = Field(description="Article headline.")
    summary: str = Field(default="", description="Short article excerpt or summary.")
    source: str = Field(default="", description="Publisher name, e.g. 'Reuters'.")
    url: str = Field(description="Direct link to the full article.")
    published_at: datetime = Field(description="UTC timestamp when the article was published.")


class WebSearchResult(BaseModel):
    """Single web snippet returned by Tavily."""

    query: str = Field(description="Search query that produced this result.")
    title: str = Field(description="Webpage title.")
    url: str = Field(description="Webpage URL.")
    content: str = Field(description="Relevant text snippet extracted by Tavily.")
    score: float | None = Field(default=None, description="Tavily relevance score (0.0 to 1.0).")
    published_at: datetime | None = Field(
        default=None, description="Publication date if returned by Tavily."
    )


class ResearchBrief(BaseModel):
    """Compact synthesis produced by each Stage 2 specialist (fundamentals, news, web)."""

    ticker: str = Field(description="Uppercase stock ticker this brief covers.")
    area: Literal["fundamentals", "news", "web"] = Field(
        description="Which Stage 2 specialist produced this brief."
    )
    summary: str = Field(description="Concise 2-4 sentence overview of findings.")
    key_points: list[str] = Field(
        default_factory=list, description="Top positive takeaways, catalysts, or metrics."
    )
    risks: list[str] = Field(
        default_factory=list, description="Key risks, headwinds, or red flags identified."
    )
    evidence_ids: list[str] = Field(
        default_factory=list, description="Evidence Store IDs supporting this brief."
    )
    sentiment_score: float | None = Field(
        default=None,
        ge=-1.0,
        le=1.0,
        description="News sentiment from -1.0 (very bearish) to 1.0 (very bullish); None if not news.",
    )


# --- Stage 3: Adversarial Debate ---


class NumericClaim(BaseModel):
    """Numeric value checked deterministically against EvidenceItem.numeric_value."""

    evidence_id: str = Field(description="Evidence Store ID containing the ground-truth number.")
    claimed_value: float = Field(description="Exact numeric value asserted in the claim statement.")


class Claim(BaseModel):
    """Single evidence-backed claim inside an adversarial debate argument."""

    statement: str = Field(description="Specific factual or analytical claim.")
    evidence_ids: list[str] = Field(
        min_length=1, description="One or more Evidence Store IDs backing this claim."
    )
    numeric_claims: list[NumericClaim] = Field(
        default_factory=list,
        description="Any numeric figures in the statement to verify deterministically in Stage 4.",
    )


class DebateArgument(BaseModel):
    """Output of a Bull, Bear, or Head-to-Head Advocate agent."""

    side: DebateSide = Field(
        description="Role argued: 'bull', 'bear', 'ticker_a_advocate', or 'ticker_b_advocate'."
    )
    ticker: str = Field(description="Uppercase stock ticker this argument focuses on.")
    thesis: str = Field(description="1-2 sentence core thesis for this side.")
    claims: list[Claim] = Field(
        min_length=1, description="Evidence-backed claims audited by the Stage 4 Fact-Checker."
    )
    caveats: list[str] = Field(
        default_factory=list, description="Main risks or conditions that could invalidate this thesis."
    )


# --- Stage 4: Two-Layer Fact-Checker & HITL #2 ---


class VerificationIssue(BaseModel):
    """Specific grounding or numerical issue flagged on a debate claim."""

    side: DebateSide = Field(description="Debate side that produced the problematic claim.")
    claim_index: int = Field(ge=0, description="0-based index into that side's claims list.")
    layer: Literal["layer1_id", "layer1_numeric", "layer2_llm"] = Field(
        description="Check that flagged this: missing ID (Python), wrong number (Python), or unsupported wording (LLM)."
    )
    severity: Literal["error", "warning"] = Field(
        default="error", description="'error' fails verification and triggers retry; 'warning' is informational."
    )
    message: str = Field(description="Actionable explanation fed back to the failing debater on retry.")
    evidence_id: str | None = Field(
        default=None, description="Cited Evidence ID involved in this issue, if applicable."
    )
    claimed_value: float | None = Field(
        default=None, description="Number stated by the debater (for layer1_numeric issues)."
    )
    expected_value: float | None = Field(
        default=None, description="Ground-truth number from EvidenceItem (for layer1_numeric issues)."
    )


class VerificationReport(BaseModel):
    """Combined output of Layer 1 (Python checks) and Layer 2 (LLM judge)."""

    passed: bool = Field(description="True when no error-level issues exist and synthesis can proceed.")
    total_claims: int = Field(ge=0, description="Total number of debate claims audited.")
    verified_claims: int = Field(ge=0, description="Number of claims that passed with zero errors.")
    verification_rate: float = Field(
        ge=0.0, le=1.0, description="Fraction of claims verified (verified_claims / total_claims)."
    )
    failing_sides: list[DebateSide] = Field(
        default_factory=list, description="Only these debate sides are re-run on a targeted retry."
    )
    issues: list[VerificationIssue] = Field(
        default_factory=list, description="All issues flagged across Layer 1 and Layer 2."
    )


class HITLEscalationDecision(BaseModel):
    """User payload returned when resuming HITL #2 (Exception Escalation)."""

    action: Literal["proceed_with_warning", "drop_unverified", "cancel"] = Field(
        description="How to handle unresolved verification failures or degraded data sources."
    )
    user_note: str | None = Field(
        default=None, description="Optional note from the user included in report warnings."
    )


# --- Stage 5: Senior Advisor Synthesizer & Final Report ---


class SingleTickerVerdict(BaseModel):
    """Final verdict for Single-Ticker Deep Dive mode."""

    ticker: str = Field(description="Uppercase stock ticker evaluated.")
    verdict: Literal["Invest", "Hold", "Avoid"] = Field(description="Overall investment stance.")
    confidence: int = Field(ge=0, le=100, description="Confidence score from 0 to 100.")
    time_horizon: str = Field(description="Recommended investment horizon, e.g. '12-18 months'.")
    executive_summary: str = Field(description="Concise decision-ready summary weighing both sides.")
    key_drivers: list[str] = Field(
        default_factory=list, description="Primary bullish/fundamental drivers behind the verdict."
    )
    bull_summary: str = Field(description="Distilled summary of the verified Bull case.")
    bear_summary: str = Field(description="Distilled summary of the verified Bear case.")
    key_risks: list[str] = Field(
        default_factory=list, description="Top downside risks to monitor."
    )
    evidence_ids: list[str] = Field(
        default_factory=list, description="Evidence Store IDs cited across this verdict."
    )


class DimensionComparison(BaseModel):
    """Single dimension comparison in Head-to-Head mode."""

    dimension: Literal["Valuation", "Growth", "Momentum", "Risk"] = Field(
        description="Evaluation dimension being compared."
    )
    winner: str = Field(description="Winning uppercase ticker symbol or 'Tie'.")
    rationale: str = Field(description="Brief explanation of why this ticker wins the dimension.")
    evidence_ids: list[str] = Field(
        default_factory=list, description="Evidence Store IDs backing this comparison."
    )


class HeadToHeadVerdict(BaseModel):
    """Final verdict for Head-to-Head Peer Comparison mode."""

    tickers: list[str] = Field(description="The two uppercase stock tickers compared.")
    winner: str = Field(description="Overall winning ticker symbol or 'Tie'.")
    confidence: int = Field(ge=0, le=100, description="Confidence score from 0 to 100.")
    executive_summary: str = Field(description="Concise comparative verdict explaining the winner.")
    dimension_comparisons: list[DimensionComparison] = Field(
        default_factory=list, description="Breakdown across Valuation, Growth, Momentum, and Risk."
    )
    investor_fit: dict[str, str] = Field(
        default_factory=dict,
        description="Which investor profile each stock fits best, keyed by ticker.",
    )
    evidence_ids: list[str] = Field(
        default_factory=list, description="Evidence Store IDs cited across this verdict."
    )


class FinalReport(BaseModel):
    """Top-level report returned by Stage 5 and persisted to PostgreSQL."""

    mode: ResearchMode = Field(description="'single' or 'compare' mode used for this run.")
    tickers: list[str] = Field(description="Analyzed ticker(s).")
    single_verdict: SingleTickerVerdict | None = Field(
        default=None, description="Populated when mode is 'single'."
    )
    head_to_head_verdict: HeadToHeadVerdict | None = Field(
        default=None, description="Populated when mode is 'compare'."
    )
    degraded_sources: list[SourceStatus] = Field(
        default_factory=list, description="Any external data sources that degraded or failed."
    )
    warnings: list[str] = Field(
        default_factory=list, description="User-facing caveats (e.g. degraded APIs or dropped claims)."
    )
    verification_summary: VerificationReport | None = Field(
        default=None, description="Final Stage 4 verification scorecard."
    )
    generated_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="UTC timestamp when the final report was generated.",
    )

"""Stage 1 (Planner + HITL #1) and Stage 2 (Data & Research Briefs) schemas."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from capital_compass.schemas.evidence import normalize_ticker

ResearchMode = Literal["single", "compare"]
SentimentLabel = Literal["positive", "neutral", "negative", "mixed"]


# ---------------------------------------------------------------------------
# Stage 1: Planner & HITL #1
# ---------------------------------------------------------------------------


class ResearchPlan(BaseModel):
    """Execution plan created by the Planner node and reviewed in HITL #1."""

    mode: ResearchMode
    tickers: list[str] = Field(description="One ticker for 'single', two for 'compare'.")
    peers_by_ticker: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Suggested sector peer tickers keyed by target ticker.",
    )
    focus_areas: list[str] = Field(
        default_factory=list,
        description="Key analytical themes identified for this research run.",
    )
    custom_question: str | None = Field(
        default=None,
        description="Optional user question added during HITL #1 for web research.",
    )

    @model_validator(mode="after")
    def _validate_tickers_and_peers(self) -> "ResearchPlan":
        self.tickers = [normalize_ticker(t) for t in self.tickers]

        if self.mode == "single" and len(self.tickers) != 1:
            raise ValueError("Single-ticker mode requires exactly 1 ticker.")
        if self.mode == "compare":
            if len(self.tickers) != 2:
                raise ValueError("Head-to-head compare mode requires exactly 2 tickers.")
            if self.tickers[0] == self.tickers[1]:
                raise ValueError("Head-to-head compare mode requires 2 distinct tickers.")

        # Normalize peer keys/values, remove duplicates, and exclude the target itself.
        normalized_peers: dict[str, list[str]] = {}
        for raw_key, raw_peers in self.peers_by_ticker.items():
            key = normalize_ticker(raw_key)
            seen: set[str] = set()
            cleaned_peers: list[str] = []
            for raw_peer in raw_peers:
                peer = normalize_ticker(raw_peer)
                if peer != key and peer not in seen:
                    seen.add(peer)
                    cleaned_peers.append(peer)
            normalized_peers[key] = cleaned_peers
        self.peers_by_ticker = normalized_peers
        return self


class HITLPlanDecision(BaseModel):
    """User resume payload returned from HITL #1 (Plan Approval interrupt)."""

    action: Literal["approve", "edit", "cancel"] = "approve"
    peers_by_ticker: dict[str, list[str]] | None = Field(
        default=None,
        description="Replacement peer lists when action == 'edit'.",
    )
    custom_question: str | None = Field(
        default=None,
        description="Optional user focus question for the Web Research agent.",
    )


# ---------------------------------------------------------------------------
# Stage 2 Raw Data Payloads (cached in Redis & stored in Frozen Snapshots)
# ---------------------------------------------------------------------------


class PricePoint(BaseModel):
    """Single daily OHLCV bar for the 1-year interactive price chart."""

    date: str = Field(description="ISO calendar date (YYYY-MM-DD).")
    open: float
    high: float
    low: float
    close: float
    volume: int = Field(ge=0)


class FundamentalsMetrics(BaseModel):
    """Normalized quantitative metrics fetched deterministically from yfinance.

    Ratio fields such as ``revenue_growth_yoy``, ``gross_margin``,
    ``operating_margin``, ``profit_margin``, and ``return_on_equity`` follow
    Yahoo Finance's decimal convention (e.g., ``0.25`` represents ``25%``).
    """

    ticker: str
    company_name: str | None = None
    sector: str | None = None
    industry: str | None = None
    currency: str = "USD"

    current_price: float | None = None
    market_cap: float | None = None
    pe_ratio: float | None = Field(default=None, description="Trailing 12M P/E ratio.")
    forward_pe: float | None = None
    price_to_sales: float | None = None
    ev_to_ebitda: float | None = None

    revenue_growth_yoy: float | None = None
    gross_margin: float | None = None
    operating_margin: float | None = None
    profit_margin: float | None = None
    return_on_equity: float | None = None

    debt_to_equity: float | None = None
    free_cash_flow: float | None = None
    total_cash: float | None = None
    total_debt: float | None = None

    analyst_target_mean: float | None = None
    fifty_two_week_high: float | None = None
    fifty_two_week_low: float | None = None

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)


class PeerComparison(BaseModel):
    """Target company benchmarked against Python-computed sector peer medians."""

    ticker: str
    peers: list[FundamentalsMetrics] = Field(default_factory=list)
    peer_medians: dict[str, float] = Field(
        default_factory=dict,
        description="Deterministic Python medians keyed by FundamentalsMetrics field name.",
    )

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)


class FundamentalsData(BaseModel):
    """Complete deterministic fundamentals bundle for one ticker."""

    ticker: str
    metrics: FundamentalsMetrics
    peer_comparison: PeerComparison | None = None
    price_history_1y: list[PricePoint] = Field(default_factory=list)
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)


class NewsArticle(BaseModel):
    """Single company news article fetched from Finnhub."""

    ticker: str
    headline: str
    summary: str = ""
    source: str = ""
    url: str
    published_at: datetime

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)


class WebSearchResult(BaseModel):
    """Single web snippet returned by the Tavily search tool."""

    query: str
    title: str
    url: str
    content: str
    score: float | None = None
    published_at: datetime | None = None


# ---------------------------------------------------------------------------
# Stage 2 Specialist Agent Briefs (LLM outputs citing Evidence Store IDs)
# ---------------------------------------------------------------------------


class FundamentalsBrief(BaseModel):
    """Structured synthesis produced by the Fundamentals & Peers agent."""

    ticker: str
    summary: str
    valuation_assessment: str
    profitability_and_growth: str
    balance_sheet_health: str
    peer_positioning: str
    key_highlights: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)


class NewsBrief(BaseModel):
    """Structured synthesis produced by the News & Sentiment agent."""

    ticker: str
    sentiment_label: SentimentLabel
    sentiment_score: float = Field(
        ge=-1.0,
        le=1.0,
        description="Normalized sentiment score from -1.0 (very negative) to +1.0 (very positive).",
    )
    summary: str
    key_catalysts: list[str] = Field(default_factory=list)
    key_risks: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)


class WebResearchBrief(BaseModel):
    """Structured synthesis produced by the bounded-loop Web Research agent."""

    ticker: str
    summary: str
    analyst_consensus: str
    recent_upgrades_downgrades: list[str] = Field(default_factory=list)
    custom_question_findings: str | None = None
    queries_executed: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)

    @field_validator("ticker")
    @classmethod
    def _validate_ticker(cls, value: str) -> str:
        return normalize_ticker(value)

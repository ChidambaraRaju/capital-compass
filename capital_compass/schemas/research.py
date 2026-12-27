"""Stage 1 (Planner + HITL #1) and Stage 2 (Data & Research Briefs) schemas."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from capital_compass.schemas.evidence import Ticker

ResearchMode = Literal["single", "compare"]


# --- Stage 1: Planner & HITL #1 ---


class ResearchPlan(BaseModel):
    """Execution plan created by the Planner node and reviewed in HITL #1."""

    mode: ResearchMode
    tickers: list[Ticker]
    peers_by_ticker: dict[Ticker, list[Ticker]] = {}
    focus_areas: list[str] = []
    custom_question: str | None = None

    @model_validator(mode="after")
    def _validate_plan(self) -> "ResearchPlan":
        if self.mode == "single" and len(self.tickers) != 1:
            raise ValueError("Single-ticker mode requires exactly 1 ticker.")
        if self.mode == "compare":
            if len(self.tickers) != 2:
                raise ValueError("Head-to-head compare mode requires exactly 2 tickers.")
            if self.tickers[0] == self.tickers[1]:
                raise ValueError("Head-to-head compare mode requires 2 distinct tickers.")

        # Deduplicate peers and exclude each target ticker from its own peer list.
        self.peers_by_ticker = {
            ticker: list(dict.fromkeys(p for p in peers if p != ticker))
            for ticker, peers in self.peers_by_ticker.items()
        }
        return self


class HITLPlanDecision(BaseModel):
    """User resume payload returned from HITL #1 (Plan Approval interrupt)."""

    action: Literal["approve", "edit", "cancel"] = "approve"
    peers_by_ticker: dict[Ticker, list[Ticker]] | None = None
    custom_question: str | None = None


# --- Stage 2: Raw Data Payloads ---


class PricePoint(BaseModel):
    """Single daily OHLCV bar for the 1-year price chart."""

    date: str  # YYYY-MM-DD
    open: float
    high: float
    low: float
    close: float
    volume: int = Field(ge=0)


class FundamentalsMetrics(BaseModel):
    """Core quantitative metrics from yfinance (ratios use decimals, e.g. 0.25 = 25%)."""

    ticker: Ticker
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


class PeerComparison(BaseModel):
    """Target company benchmarked against Python-computed sector peer medians."""

    ticker: Ticker
    peers: list[FundamentalsMetrics] = []
    peer_medians: dict[str, float] = {}


class FundamentalsData(BaseModel):
    """Complete deterministic fundamentals bundle for one ticker."""

    ticker: Ticker
    metrics: FundamentalsMetrics
    peer_comparison: PeerComparison | None = None
    price_history_1y: list[PricePoint] = []
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class NewsArticle(BaseModel):
    """Single company news article fetched from Finnhub."""

    ticker: Ticker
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


# --- Stage 2: Specialist Agent Briefs ---


class FundamentalsBrief(BaseModel):
    """Structured synthesis produced by the Fundamentals & Peers agent."""

    ticker: Ticker
    summary: str
    valuation_assessment: str
    profitability_and_growth: str
    balance_sheet_health: str
    peer_positioning: str
    key_highlights: list[str] = []
    evidence_ids: list[str] = []


class NewsBrief(BaseModel):
    """Structured synthesis produced by the News & Sentiment agent."""

    ticker: Ticker
    sentiment_label: Literal["positive", "neutral", "negative", "mixed"]
    sentiment_score: float = Field(ge=-1.0, le=1.0)
    summary: str
    key_catalysts: list[str] = []
    key_risks: list[str] = []
    evidence_ids: list[str] = []


class WebResearchBrief(BaseModel):
    """Structured synthesis produced by the bounded-loop Web Research agent."""

    ticker: Ticker
    summary: str
    analyst_consensus: str
    recent_upgrades_downgrades: list[str] = []
    custom_question_findings: str | None = None
    queries_executed: list[str] = []
    evidence_ids: list[str] = []

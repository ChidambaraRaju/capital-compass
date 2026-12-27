"""Deterministic Evidence Store registration helpers.

Every external fact (yfinance metric, peer median, Finnhub news article, or
Tavily web snippet) is registered under a short, ticker-prefixed Evidence ID
such as ``FIN-NVDA-PE``, ``PEER-NVDA-MEDIAN-PE``, ``NEWS-NVDA-01``, or
``WEB-NVDA-01``. Ticker prefixes prevent key collisions when Head-to-Head mode
runs 6 parallel research branches simultaneously.
"""

from dataclasses import dataclass

from capital_compass.data.yfinance_client import compute_one_year_return
from capital_compass.schemas import (
    EvidenceItem,
    FundamentalsData,
    NewsArticle,
    WebSearchResult,
    normalize_ticker,
)


@dataclass(frozen=True)
class _MetricSpec:
    """Formatting metadata for one numeric FundamentalsMetrics field."""

    id_suffix: str
    label: str
    kind: str  # "ratio" | "percent" | "currency" | "large_currency" | "number"


# Maps FundamentalsMetrics field names to deterministic Evidence ID suffixes
# and human-readable display formats.
_METRIC_SPECS: dict[str, _MetricSpec] = {
    "current_price": _MetricSpec("PRICE", "Current Share Price", "currency"),
    "market_cap": _MetricSpec("MCAP", "Market Cap", "large_currency"),
    "pe_ratio": _MetricSpec("PE", "Trailing P/E Ratio", "ratio"),
    "forward_pe": _MetricSpec("FWD-PE", "Forward P/E Ratio", "ratio"),
    "price_to_sales": _MetricSpec("PS", "Price-to-Sales Ratio", "ratio"),
    "ev_to_ebitda": _MetricSpec("EV-EBITDA", "EV/EBITDA", "ratio"),
    "revenue_growth_yoy": _MetricSpec("REV-GROWTH", "Revenue Growth (YoY)", "percent"),
    "gross_margin": _MetricSpec("GROSS-MARGIN", "Gross Margin", "percent"),
    "operating_margin": _MetricSpec("OP-MARGIN", "Operating Margin", "percent"),
    "profit_margin": _MetricSpec("PROFIT-MARGIN", "Profit Margin", "percent"),
    "return_on_equity": _MetricSpec("ROE", "Return on Equity", "percent"),
    "debt_to_equity": _MetricSpec("DEBT-EQUITY", "Debt-to-Equity", "number"),
    "free_cash_flow": _MetricSpec("FCF", "Free Cash Flow", "large_currency"),
    "total_cash": _MetricSpec("CASH", "Total Cash", "large_currency"),
    "total_debt": _MetricSpec("DEBT", "Total Debt", "large_currency"),
    "analyst_target_mean": _MetricSpec("ANALYST-TARGET", "Analyst Mean Target Price", "currency"),
    "fifty_two_week_high": _MetricSpec("52W-HIGH", "52-Week High", "currency"),
    "fifty_two_week_low": _MetricSpec("52W-LOW", "52-Week Low", "currency"),
}


def _format_metric_value(value: float, kind: str, currency: str = "USD") -> str:
    """Format a raw numeric metric cleanly for LLM prompts and UI citation popovers."""
    if kind == "ratio":
        return f"{value:.2f}x"
    if kind == "percent":
        return f"{value * 100:.2f}% ({value:.4f})"
    if kind == "currency":
        return f"{currency} {value:,.2f}"
    if kind == "large_currency":
        abs_val = abs(value)
        if abs_val >= 1_000_000_000_000:
            return f"{currency} {value / 1_000_000_000_000:.2f}T"
        if abs_val >= 1_000_000_000:
            return f"{currency} {value / 1_000_000_000:.2f}B"
        if abs_val >= 1_000_000:
            return f"{currency} {value / 1_000_000:.2f}M"
        return f"{currency} {value:,.0f}"
    return f"{value:.2f}"


def register_fundamentals_evidence(data: FundamentalsData) -> dict[str, EvidenceItem]:
    """Create ``FIN-{TICKER}-*`` and ``PEER-{TICKER}-MEDIAN-*`` EvidenceItems."""
    ticker = normalize_ticker(data.ticker)
    currency = data.metrics.currency
    items: dict[str, EvidenceItem] = {}

    # 1. Target company fundamentals metrics
    for field_name, spec in _METRIC_SPECS.items():
        value = getattr(data.metrics, field_name)
        if value is None:
            continue
        evidence_id = f"FIN-{ticker}-{spec.id_suffix}"
        formatted = _format_metric_value(value, spec.kind, currency=currency)
        items[evidence_id] = EvidenceItem(
            id=evidence_id,
            source_type="fundamentals",
            ticker=ticker,
            title=f"{ticker} {spec.label}",
            content=f"{ticker} {spec.label}: {formatted}",
            metric_key=field_name,
            numeric_value=value,
            fetched_at=data.fetched_at,
        )

    # 2. Deterministic 1-year price return (if 1Y history is available)
    one_year_return = compute_one_year_return(data.price_history_1y)
    if one_year_return is not None:
        evidence_id = f"FIN-{ticker}-1Y-RETURN"
        formatted = _format_metric_value(one_year_return, "percent", currency=currency)
        items[evidence_id] = EvidenceItem(
            id=evidence_id,
            source_type="fundamentals",
            ticker=ticker,
            title=f"{ticker} 1-Year Price Return",
            content=f"{ticker} 1-Year Price Return: {formatted}",
            metric_key="one_year_return",
            numeric_value=one_year_return,
            fetched_at=data.fetched_at,
        )

    # 3. Python-computed sector peer medians
    if data.peer_comparison and data.peer_comparison.peer_medians:
        peer_names = ", ".join(peer.ticker for peer in data.peer_comparison.peers)
        peer_context = f" ({peer_names})" if peer_names else ""
        for field_name, median_val in data.peer_comparison.peer_medians.items():
            spec = _METRIC_SPECS.get(field_name)
            if spec is None:
                continue
            evidence_id = f"PEER-{ticker}-MEDIAN-{spec.id_suffix}"
            formatted = _format_metric_value(median_val, spec.kind, currency=currency)
            items[evidence_id] = EvidenceItem(
                id=evidence_id,
                source_type="peers",
                ticker=ticker,
                title=f"{ticker} Peer Median {spec.label}",
                content=f"Peer median {spec.label}{peer_context}: {formatted}",
                metric_key=f"peer_median_{field_name}",
                numeric_value=median_val,
                fetched_at=data.fetched_at,
            )

    return items


def register_news_evidence(
    ticker: str,
    articles: list[NewsArticle],
    *,
    start_index: int = 1,
) -> dict[str, EvidenceItem]:
    """Create ``NEWS-{TICKER}-XX`` EvidenceItems from Finnhub NewsArticle records."""
    norm_ticker = normalize_ticker(ticker)
    items: dict[str, EvidenceItem] = {}

    for offset, article in enumerate(articles):
        index = start_index + offset
        evidence_id = f"NEWS-{norm_ticker}-{index:02d}"
        pub_date = article.published_at.strftime("%Y-%m-%d")
        source_prefix = f"[{article.source} | {pub_date}]" if article.source else f"[{pub_date}]"
        snippet = f"{source_prefix} {article.headline}"
        if article.summary:
            snippet = f"{snippet} — {article.summary[:400]}"

        items[evidence_id] = EvidenceItem(
            id=evidence_id,
            source_type="news",
            ticker=norm_ticker,
            title=article.headline,
            content=snippet,
            url=article.url,
            published_at=article.published_at,
        )

    return items


def next_evidence_index(
    existing_store: dict[str, EvidenceItem],
    prefix: str,
) -> int:
    """Return the next 1-based sequence number for IDs matching ``{prefix}-XX``."""
    highest = 0
    expected_prefix = f"{prefix}-"
    for key in existing_store:
        if not key.startswith(expected_prefix):
            continue
        suffix = key[len(expected_prefix) :]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return highest + 1


def register_web_evidence(
    ticker: str,
    results: list[WebSearchResult],
    *,
    existing_store: dict[str, EvidenceItem] | None = None,
    start_index: int | None = None,
) -> dict[str, EvidenceItem]:
    """Create ``WEB-{TICKER}-XX`` EvidenceItems from Tavily WebSearchResult records.

    When ``existing_store`` is passed (e.g., across multiple tool calls inside
    the Web Research agent's bounded loop), numbering automatically continues
    after the highest existing ``WEB-{TICKER}-XX`` ID.
    """
    norm_ticker = normalize_ticker(ticker)
    prefix = f"WEB-{norm_ticker}"

    if start_index is None:
        base_index = next_evidence_index(existing_store, prefix) if existing_store else 1
    else:
        base_index = start_index

    items: dict[str, EvidenceItem] = {}
    for offset, result in enumerate(results):
        index = base_index + offset
        evidence_id = f"{prefix}-{index:02d}"
        snippet = result.content.strip()[:600]
        content = f"[Query: {result.query}] {result.title}: {snippet}" if snippet else result.title

        items[evidence_id] = EvidenceItem(
            id=evidence_id,
            source_type="web",
            ticker=norm_ticker,
            title=result.title,
            content=content,
            url=result.url,
            published_at=result.published_at,
        )

    return items


def format_evidence_for_prompt(
    evidence: dict[str, EvidenceItem] | list[EvidenceItem],
) -> str:
    """Render EvidenceItems as compact ``[ID] content`` lines for LLM prompts."""
    items = list(evidence.values()) if isinstance(evidence, dict) else evidence
    if not items:
        return "(No evidence items available.)"
    return "\n".join(f"[{item.id}] {item.content}" for item in items)

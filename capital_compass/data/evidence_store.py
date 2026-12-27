"""Deterministic Evidence Store registration helpers.

Every external fact gets a short, ticker-prefixed Evidence ID (``FIN-NVDA-PE``,
``PEER-NVDA-MEDIAN-PE``, ``NEWS-NVDA-01``, ``WEB-NVDA-01``) so parallel
Head-to-Head branches never collide and Stage 4 can verify numeric claims.
"""

from capital_compass.data.yfinance_client import compute_one_year_return
from capital_compass.schemas import (
    EvidenceItem,
    FundamentalsData,
    NewsArticle,
    WebSearchResult,
    normalize_ticker,
)

# FundamentalsMetrics field -> (evidence ID suffix, display label, format kind)
_METRICS: dict[str, tuple[str, str, str]] = {
    "current_price": ("PRICE", "Current Share Price", "currency"),
    "market_cap": ("MCAP", "Market Cap", "currency"),
    "pe_ratio": ("PE", "Trailing P/E Ratio", "ratio"),
    "forward_pe": ("FWD-PE", "Forward P/E Ratio", "ratio"),
    "revenue_growth_yoy": ("REV-GROWTH", "Revenue Growth (YoY)", "percent"),
    "gross_margin": ("GROSS-MARGIN", "Gross Margin", "percent"),
    "operating_margin": ("OP-MARGIN", "Operating Margin", "percent"),
    "return_on_equity": ("ROE", "Return on Equity", "percent"),
    "debt_to_equity": ("DEBT-EQUITY", "Debt-to-Equity", "number"),
    "free_cash_flow": ("FCF", "Free Cash Flow", "currency"),
}


def _format_value(value: float, kind: str, currency: str = "USD") -> str:
    """Format a numeric metric for prompts (raw float stays in ``numeric_value``)."""
    if kind == "ratio":
        return f"{value:.2f}x"
    if kind == "percent":
        return f"{value:.2%}"
    if kind == "currency":
        for scale, unit in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
            if abs(value) >= scale:
                return f"{currency} {value / scale:.2f}{unit}"
        return f"{currency} {value:,.2f}"
    return f"{value:.2f}"


def register_fundamentals_evidence(data: FundamentalsData) -> dict[str, EvidenceItem]:
    """Create ``FIN-{TICKER}-*`` and ``PEER-{TICKER}-MEDIAN-*`` EvidenceItems."""
    ticker = normalize_ticker(data.ticker)
    currency = data.metrics.currency
    items: dict[str, EvidenceItem] = {}

    # 1. Target company metrics
    for field_name, (suffix, label, kind) in _METRICS.items():
        value = getattr(data.metrics, field_name)
        if value is None:
            continue
        eid = f"FIN-{ticker}-{suffix}"
        items[eid] = EvidenceItem(
            id=eid,
            source_type="fundamentals",
            ticker=ticker,
            title=f"{ticker} {label}",
            content=f"{ticker} {label}: {_format_value(value, kind, currency)}",
            metric_key=field_name,
            numeric_value=value,
            fetched_at=data.fetched_at,
        )

    # 2. Deterministic 1-year price return
    one_year_return = compute_one_year_return(data.price_history_1y)
    if one_year_return is not None:
        eid = f"FIN-{ticker}-1Y-RETURN"
        items[eid] = EvidenceItem(
            id=eid,
            source_type="fundamentals",
            ticker=ticker,
            title=f"{ticker} 1-Year Price Return",
            content=f"{ticker} 1-Year Price Return: {one_year_return:.2%}",
            metric_key="one_year_return",
            numeric_value=one_year_return,
            fetched_at=data.fetched_at,
        )

    # 3. Sector peer medians
    if data.peer_comparison and data.peer_comparison.peer_medians:
        peers = ", ".join(p.ticker for p in data.peer_comparison.peers)
        peer_note = f" ({peers})" if peers else ""
        for field_name, median_val in data.peer_comparison.peer_medians.items():
            if field_name not in _METRICS:
                continue
            suffix, label, kind = _METRICS[field_name]
            eid = f"PEER-{ticker}-MEDIAN-{suffix}"
            items[eid] = EvidenceItem(
                id=eid,
                source_type="peers",
                ticker=ticker,
                title=f"{ticker} Peer Median {label}",
                content=f"Peer median {label}{peer_note}: {_format_value(median_val, kind, currency)}",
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
    """Create ``NEWS-{TICKER}-XX`` EvidenceItems from Finnhub articles."""
    norm_ticker = normalize_ticker(ticker)
    items: dict[str, EvidenceItem] = {}

    for idx, article in enumerate(articles, start=start_index):
        eid = f"NEWS-{norm_ticker}-{idx:02d}"
        pub_date = article.published_at.strftime("%Y-%m-%d")
        meta = f"{article.source} | {pub_date}" if article.source else pub_date
        summary = f" — {article.summary[:400]}" if article.summary else ""
        items[eid] = EvidenceItem(
            id=eid,
            source_type="news",
            ticker=norm_ticker,
            title=article.headline,
            content=f"[{meta}] {article.headline}{summary}",
            url=article.url,
            published_at=article.published_at,
        )

    return items


def next_evidence_index(existing_store: dict[str, EvidenceItem], prefix: str) -> int:
    """Return the next 1-based sequence number for IDs matching ``{prefix}-XX``."""
    head = f"{prefix}-"
    suffixes = (key.removeprefix(head) for key in existing_store if key.startswith(head))
    return max((int(s) for s in suffixes if s.isdigit()), default=0) + 1


def register_web_evidence(
    ticker: str,
    results: list[WebSearchResult],
    *,
    existing_store: dict[str, EvidenceItem] | None = None,
    start_index: int | None = None,
) -> dict[str, EvidenceItem]:
    """Create ``WEB-{TICKER}-XX`` EvidenceItems, continuing from ``existing_store`` if provided."""
    norm_ticker = normalize_ticker(ticker)
    prefix = f"WEB-{norm_ticker}"
    if start_index is None:
        start_index = next_evidence_index(existing_store or {}, prefix)

    items: dict[str, EvidenceItem] = {}
    for idx, result in enumerate(results, start=start_index):
        eid = f"{prefix}-{idx:02d}"
        snippet = result.content.strip()[:600]
        content = f"[Query: {result.query}] {result.title}: {snippet}" if snippet else result.title
        items[eid] = EvidenceItem(
            id=eid,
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
    items = evidence.values() if isinstance(evidence, dict) else evidence
    return "\n".join(f"[{item.id}] {item.content}" for item in items) or "(No evidence items available.)"

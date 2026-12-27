"""Async yfinance client for fundamentals, 1Y OHLCV history, and peer median math."""

import asyncio
import logging
import math
from collections.abc import Callable
from functools import partial
from statistics import median
from typing import Any

import yfinance as yf

from capital_compass.config import DataMode, get_settings
from capital_compass.data.cache import RedisCache
from capital_compass.data.snapshots import SnapshotNotFoundError, SnapshotStore, get_or_fetch
from capital_compass.schemas import (
    FundamentalsData,
    FundamentalsMetrics,
    PeerComparison,
    PricePoint,
    SourceStatus,
    normalize_ticker,
)

logger = logging.getLogger(__name__)

# Maps FundamentalsMetrics field names -> Yahoo Finance `ticker.info` keys.
_NUMERIC_FIELD_MAP: dict[str, str] = {
    "market_cap": "marketCap",
    "pe_ratio": "trailingPE",
    "forward_pe": "forwardPE",
    "price_to_sales": "priceToSalesTrailing12Months",
    "ev_to_ebitda": "enterpriseToEbitda",
    "revenue_growth_yoy": "revenueGrowth",
    "gross_margin": "grossMargins",
    "operating_margin": "operatingMargins",
    "profit_margin": "profitMargins",
    "return_on_equity": "returnOnEquity",
    "debt_to_equity": "debtToEquity",
    "free_cash_flow": "freeCashflow",
    "total_cash": "totalCash",
    "total_debt": "totalDebt",
    "analyst_target_mean": "targetMeanPrice",
    "fifty_two_week_high": "fiftyTwoWeekHigh",
    "fifty_two_week_low": "fiftyTwoWeekLow",
}

# Metrics included in deterministic Python peer-median benchmarking.
PEER_MEDIAN_FIELDS: tuple[str, ...] = (
    "pe_ratio",
    "forward_pe",
    "price_to_sales",
    "ev_to_ebitda",
    "revenue_growth_yoy",
    "gross_margin",
    "operating_margin",
    "profit_margin",
    "return_on_equity",
    "debt_to_equity",
)

RawTickerFetcher = Callable[[str, bool], tuple[FundamentalsMetrics, list[PricePoint]]]


# ---------------------------------------------------------------------------
# Pure Python parsing & deterministic math helpers (zero network / zero LLM)
# ---------------------------------------------------------------------------


def _to_float(value: Any) -> float | None:
    """Safely convert a raw Yahoo Finance value to a finite float (or None)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(parsed) or math.isinf(parsed):
        return None
    return parsed


def extract_fundamentals_metrics(ticker: str, info: dict[str, Any]) -> FundamentalsMetrics:
    """Deterministically map Yahoo Finance ``ticker.info`` into FundamentalsMetrics."""
    numeric_values = {
        field: _to_float(info.get(yf_key))
        for field, yf_key in _NUMERIC_FIELD_MAP.items()
    }
    return FundamentalsMetrics(
        ticker=normalize_ticker(ticker),
        company_name=info.get("shortName") or info.get("longName"),
        sector=info.get("sector"),
        industry=info.get("industry"),
        currency=info.get("currency") or "USD",
        current_price=_to_float(info.get("currentPrice") or info.get("regularMarketPrice")),
        **numeric_values,
    )


def compute_peer_medians(peers: list[FundamentalsMetrics]) -> dict[str, float]:
    """Compute exact peer medians in plain Python, ignoring missing (None) values."""
    medians: dict[str, float] = {}
    for field_name in PEER_MEDIAN_FIELDS:
        values = [val for peer in peers if (val := getattr(peer, field_name)) is not None]
        if values:
            medians[field_name] = round(float(median(values)), 4)
    return medians


def compute_one_year_return(price_history: list[PricePoint]) -> float | None:
    """Compute 1-year price return as a decimal ratio (e.g., 0.25 == +25%)."""
    if len(price_history) < 2:
        return None
    first_close = price_history[0].close
    last_close = price_history[-1].close
    if first_close <= 0:
        return None
    return round((last_close - first_close) / first_close, 4)


def _extract_price_history(history_df: Any) -> list[PricePoint]:
    """Convert a yfinance pandas DataFrame into a list of PricePoint models."""
    if history_df is None or getattr(history_df, "empty", True):
        return []

    points: list[PricePoint] = []
    for timestamp, row in history_df.iterrows():
        open_p = _to_float(row.get("Open"))
        high_p = _to_float(row.get("High"))
        low_p = _to_float(row.get("Low"))
        close_p = _to_float(row.get("Close"))
        volume_raw = _to_float(row.get("Volume"))
        if None in (open_p, high_p, low_p, close_p):
            continue

        date_str = timestamp.strftime("%Y-%m-%d") if hasattr(timestamp, "strftime") else str(timestamp)[:10]
        points.append(
            PricePoint(
                date=date_str,
                open=round(open_p, 4),
                high=round(high_p, 4),
                low=round(low_p, 4),
                close=round(close_p, 4),
                volume=max(0, int(volume_raw or 0)),
            )
        )
    return points


def _fetch_ticker_raw_sync(
    ticker: str,
    include_history: bool = True,
) -> tuple[FundamentalsMetrics, list[PricePoint]]:
    """Blocking yfinance call (always run inside ``asyncio.to_thread``)."""
    norm_ticker = normalize_ticker(ticker)
    yf_ticker = yf.Ticker(norm_ticker)
    info = yf_ticker.info or {}

    metrics = extract_fundamentals_metrics(norm_ticker, info)
    if metrics.current_price is None and metrics.market_cap is None and metrics.company_name is None:
        raise ValueError(f"No yfinance fundamentals found for ticker '{norm_ticker}'.")

    history: list[PricePoint] = []
    if include_history:
        df = yf_ticker.history(period="1y", auto_adjust=False)
        history = _extract_price_history(df)

    return metrics, history


def _clean_peer_list(target_ticker: str, peer_tickers: list[str] | None) -> list[str]:
    """Normalize, deduplicate, and exclude the target ticker from the peer list."""
    if not peer_tickers:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw_peer in peer_tickers:
        peer = normalize_ticker(raw_peer)
        if peer != target_ticker and peer not in seen:
            seen.add(peer)
            cleaned.append(peer)
    return cleaned


# ---------------------------------------------------------------------------
# Async client class
# ---------------------------------------------------------------------------


class YFinanceClient:
    """Async client for Yahoo Finance fundamentals, 1Y OHLCV, and peer medians."""

    def __init__(
        self,
        *,
        cache: RedisCache | None = None,
        snapshot_store: SnapshotStore | None = None,
        mode: DataMode | None = None,
        timeout_seconds: float = 20.0,
        raw_fetcher: RawTickerFetcher = _fetch_ticker_raw_sync,
    ) -> None:
        self._cache = cache
        self._snapshot_store = snapshot_store
        self._mode = mode
        self._timeout_seconds = timeout_seconds
        self._raw_fetcher = raw_fetcher

    async def get_fundamentals(
        self,
        ticker: str,
        peer_tickers: list[str] | None = None,
    ) -> tuple[FundamentalsData | None, SourceStatus]:
        """Fetch target fundamentals, 1Y history, and Python-computed peer medians.

        Returns ``(FundamentalsData | None, SourceStatus)`` so provider errors or
        timeouts degrade cleanly instead of crashing the research graph.
        """
        norm_ticker = normalize_ticker(ticker)
        peers = _clean_peer_list(norm_ticker, peer_tickers)
        settings = get_settings()

        # Include sorted peer symbols in the key so editing peers in HITL #1
        # never collides with a cached bundle using different peers.
        key = norm_ticker if not peers else f"{norm_ticker}__{'_'.join(sorted(peers))}"
        peer_failures: list[str] = []

        try:
            data = await get_or_fetch(
                namespace="yfinance_fundamentals",
                key=key,
                value_type=FundamentalsData,
                fetcher=partial(self._fetch_live, norm_ticker, peers, peer_failures),
                ttl_seconds=settings.cache_ttl_fundamentals_seconds,
                mode=self._mode,
                cache=self._cache,
                snapshot_store=self._snapshot_store,
            )
        except SnapshotNotFoundError:
            raise
        except Exception as exc:
            logger.warning("yfinance fetch failed for '%s': %s", norm_ticker, exc)
            return None, SourceStatus(
                source="yfinance",
                ticker=norm_ticker,
                status="failed",
                error_message=str(exc),
            )

        if peers and len(peer_failures) == len(peers):
            return data, SourceStatus(
                source="yfinance",
                ticker=norm_ticker,
                status="degraded",
                error_message=f"Target metrics loaded, but all peer fetches failed: {', '.join(peer_failures)}",
            )

        return data, SourceStatus(source="yfinance", ticker=norm_ticker, status="ok")

    async def _fetch_one(
        self,
        ticker: str,
        *,
        include_history: bool,
    ) -> tuple[FundamentalsMetrics, list[PricePoint]]:
        """Run the blocking yfinance call in a worker thread with a strict timeout."""
        return await asyncio.wait_for(
            asyncio.to_thread(self._raw_fetcher, ticker, include_history),
            timeout=self._timeout_seconds,
        )

    async def _fetch_live(
        self,
        ticker: str,
        peers: list[str],
        peer_failures: list[str],
    ) -> FundamentalsData:
        target_metrics, price_history = await self._fetch_one(ticker, include_history=True)
        peer_comparison = await self._fetch_peer_comparison(ticker, peers, peer_failures) if peers else None
        return FundamentalsData(
            ticker=ticker,
            metrics=target_metrics,
            peer_comparison=peer_comparison,
            price_history_1y=price_history,
        )

    async def _fetch_peer_comparison(
        self,
        ticker: str,
        peers: list[str],
        peer_failures: list[str],
    ) -> PeerComparison:
        """Fetch peer metrics concurrently; a single failing peer won't fail the rest."""
        results = await asyncio.gather(
            *(self._fetch_one(symbol, include_history=False) for symbol in peers),
            return_exceptions=True,
        )

        valid_peers: list[FundamentalsMetrics] = []
        for symbol, result in zip(peers, results, strict=True):
            if isinstance(result, Exception):
                logger.warning("Failed to fetch peer '%s' for '%s': %s", symbol, ticker, result)
                peer_failures.append(symbol)
            else:
                peer_metrics, _ = result
                valid_peers.append(peer_metrics)

        return PeerComparison(
            ticker=ticker,
            peers=valid_peers,
            peer_medians=compute_peer_medians(valid_peers),
        )

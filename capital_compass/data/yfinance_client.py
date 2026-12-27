"""Async yfinance client for fundamentals, 1Y OHLCV history, and peer median math."""

import asyncio
import logging
import math
from collections.abc import Callable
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

# FundamentalsMetrics field -> Yahoo Finance `ticker.info` key.
_NUMERIC_FIELD_MAP: dict[str, str] = {
    "market_cap": "marketCap",
    "pe_ratio": "trailingPE",
    "forward_pe": "forwardPE",
    "revenue_growth_yoy": "revenueGrowth",
    "gross_margin": "grossMargins",
    "operating_margin": "operatingMargins",
    "return_on_equity": "returnOnEquity",
    "debt_to_equity": "debtToEquity",
    "free_cash_flow": "freeCashflow",
}

PEER_MEDIAN_FIELDS: tuple[str, ...] = (
    "pe_ratio",
    "forward_pe",
    "revenue_growth_yoy",
    "gross_margin",
    "operating_margin",
    "return_on_equity",
    "debt_to_equity",
)


def _to_float(value: Any) -> float | None:
    """Convert a raw Yahoo Finance value to a finite float, or None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def extract_fundamentals_metrics(ticker: str, info: dict[str, Any]) -> FundamentalsMetrics:
    """Map Yahoo Finance ``ticker.info`` into a typed FundamentalsMetrics model."""
    return FundamentalsMetrics(
        ticker=normalize_ticker(ticker),
        company_name=info.get("shortName") or info.get("longName"),
        sector=info.get("sector"),
        industry=info.get("industry"),
        currency=info.get("currency") or "USD",
        current_price=_to_float(info.get("currentPrice") or info.get("regularMarketPrice")),
        **{field: _to_float(info.get(yf_key)) for field, yf_key in _NUMERIC_FIELD_MAP.items()},
    )


def compute_peer_medians(peers: list[FundamentalsMetrics]) -> dict[str, float]:
    """Compute exact peer medians in plain Python, ignoring missing values."""
    medians: dict[str, float] = {}
    for field in PEER_MEDIAN_FIELDS:
        values: list[float] = []
        for peer in peers:
            val = getattr(peer, field)
            if val is not None:
                values.append(val)
        if values:
            medians[field] = round(float(median(values)), 4)
    return medians


def compute_one_year_return(price_history: list[PricePoint]) -> float | None:
    """Compute 1-year price return as a decimal ratio (e.g., 0.25 == +25%)."""
    if len(price_history) < 2 or price_history[0].close <= 0:
        return None
    first, last = price_history[0].close, price_history[-1].close
    return round((last - first) / first, 4)


def _fetch_ticker_sync(ticker: str, include_history: bool = True) -> tuple[FundamentalsMetrics, list[PricePoint]]:
    """Blocking yfinance call (always run inside ``asyncio.to_thread``)."""
    norm_ticker = normalize_ticker(ticker)
    yf_ticker = yf.Ticker(norm_ticker)
    metrics = extract_fundamentals_metrics(norm_ticker, yf_ticker.info or {})
    if metrics.current_price is None and metrics.market_cap is None and metrics.company_name is None:
        raise ValueError(f"No yfinance fundamentals found for '{norm_ticker}'.")

    if not include_history:
        return metrics, []

    df = yf_ticker.history(period="1y", auto_adjust=False)
    if df is None or getattr(df, "empty", True):
        return metrics, []

    history: list[PricePoint] = []
    for ts, row in df.iterrows():
        open_p, high_p, low_p, close_p = (_to_float(row.get(col)) for col in ("Open", "High", "Low", "Close"))
        if open_p is None or high_p is None or low_p is None or close_p is None:
            continue
        history.append(
            PricePoint(
                date=str(ts)[:10],
                open=round(open_p, 4),
                high=round(high_p, 4),
                low=round(low_p, 4),
                close=round(close_p, 4),
                volume=max(0, int(_to_float(row.get("Volume")) or 0)),
            )
        )
    return metrics, history


class YFinanceClient:
    """Async client for Yahoo Finance fundamentals, 1Y OHLCV, and peer medians."""

    def __init__(
        self,
        *,
        cache: RedisCache | None = None,
        snapshot_store: SnapshotStore | None = None,
        mode: DataMode | None = None,
        timeout_seconds: float = 20.0,
        raw_fetcher: Callable[[str, bool], tuple[FundamentalsMetrics, list[PricePoint]]] = _fetch_ticker_sync,
    ) -> None:
        self._cache = cache
        self._snapshot_store = snapshot_store
        self._mode = mode
        self._timeout_seconds = timeout_seconds
        self._raw_fetcher = raw_fetcher

    async def _fetch_one(self, ticker: str, include_history: bool) -> tuple[FundamentalsMetrics, list[PricePoint]]:
        return await asyncio.wait_for(
            asyncio.to_thread(self._raw_fetcher, ticker, include_history),
            timeout=self._timeout_seconds,
        )

    async def get_fundamentals(
        self,
        ticker: str,
        peer_tickers: list[str] | None = None,
    ) -> tuple[FundamentalsData | None, SourceStatus]:
        """Fetch target fundamentals, 1Y history, and peer medians with graceful degradation."""
        norm_ticker = normalize_ticker(ticker)
        peers = sorted({normalize_ticker(p) for p in (peer_tickers or [])} - {norm_ticker})
        # Include peers in the key so editing peers in HITL #1 never hits a stale bundle.
        key = f"{norm_ticker}__{'_'.join(peers)}" if peers else norm_ticker

        async def fetch_live() -> FundamentalsData:
            metrics, history = await self._fetch_one(norm_ticker, include_history=True)
            if not peers:
                return FundamentalsData(ticker=norm_ticker, metrics=metrics, price_history_1y=history)

            results = await asyncio.gather(
                *(self._fetch_one(symbol, include_history=False) for symbol in peers),
                return_exceptions=True,
            )
            valid_peers: list[FundamentalsMetrics] = []
            for symbol, res in zip(peers, results, strict=True):
                if isinstance(res, Exception):
                    logger.warning("Peer fetch failed for '%s': %s", symbol, res)
                else:
                    valid_peers.append(res[0])

            return FundamentalsData(
                ticker=norm_ticker,
                metrics=metrics,
                peer_comparison=PeerComparison(
                    ticker=norm_ticker,
                    peers=valid_peers,
                    peer_medians=compute_peer_medians(valid_peers),
                ),
                price_history_1y=history,
            )

        try:
            data = await get_or_fetch(
                namespace="yfinance_fundamentals",
                key=key,
                value_type=FundamentalsData,
                fetcher=fetch_live,
                ttl_seconds=get_settings().cache_ttl_fundamentals_seconds,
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
                error_message=str(exc) or type(exc).__name__,
            )

        if peers and (data.peer_comparison is None or not data.peer_comparison.peers):
            return data, SourceStatus(
                source="yfinance",
                ticker=norm_ticker,
                status="degraded",
                error_message=f"Target metrics loaded, but all peer fetches failed: {', '.join(peers)}",
            )

        return data, SourceStatus(source="yfinance", ticker=norm_ticker, status="ok")

"""Async yfinance client for fundamentals, 1Y OHLCV history, and peer median math."""

import asyncio
import logging
import math
from collections.abc import Callable
from statistics import median
from typing import Any

import yfinance as yf

from capital_compass.config import get_settings
from capital_compass.data.cache import RedisCache, make_cache_key
from capital_compass.schemas import (
    FundamentalsData,
    FundamentalsMetrics,
    PricePoint,
    SourceStatus,
    normalize_ticker,
)

logger = logging.getLogger(__name__)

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
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def extract_fundamentals_metrics(ticker: str, info: dict[str, Any]) -> FundamentalsMetrics:
    """Map Yahoo Finance `ticker.info` into a typed FundamentalsMetrics model."""
    # Check currentPrice through _to_float first so a NaN value falls back to regularMarketPrice.
    current_price = _to_float(info.get("currentPrice"))
    if current_price is None:
        current_price = _to_float(info.get("regularMarketPrice"))

    numeric_fields = {
        field: _to_float(info.get(yf_key)) for field, yf_key in _NUMERIC_FIELD_MAP.items()
    }
    # Yahoo Finance returns debtToEquity as a percentage (e.g. 152.4 -> 1.524x); normalize to ratio.
    if numeric_fields["debt_to_equity"] is not None:
        numeric_fields["debt_to_equity"] = round(numeric_fields["debt_to_equity"] / 100.0, 4)

    return FundamentalsMetrics(
        ticker=normalize_ticker(ticker),
        company_name=info.get("shortName") or info.get("longName"),
        sector=info.get("sector"),
        industry=info.get("industry"),
        currency=info.get("currency") or "USD",
        current_price=current_price,
        **numeric_fields,
    )


def compute_peer_medians(peers: list[FundamentalsMetrics]) -> dict[str, float]:
    """Compute exact peer medians in plain Python, ignoring missing values."""
    medians: dict[str, float] = {}
    for field in PEER_MEDIAN_FIELDS:
        values = [val for peer in peers if (val := getattr(peer, field)) is not None]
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
    """Blocking yfinance call (always run inside `asyncio.to_thread`)."""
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
        ohlc = [_to_float(row.get(col)) for col in ("Open", "High", "Low", "Close")]
        if any(val is None for val in ohlc):
            continue
        open_p, high_p, low_p, close_p = (round(val, 4) for val in ohlc)  # type: ignore[arg-type]
        history.append(
            PricePoint(
                date=str(ts)[:10],
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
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
        timeout_seconds: float = 20.0,
        raw_fetcher: Callable[[str, bool], tuple[FundamentalsMetrics, list[PricePoint]]] = _fetch_ticker_sync,
    ) -> None:
        self._cache = cache
        self._timeout_seconds = timeout_seconds
        self._raw_fetcher = raw_fetcher

    async def _fetch_one(self, ticker: str, include_history: bool) -> tuple[FundamentalsMetrics, list[PricePoint]]:
        return await asyncio.wait_for(
            asyncio.to_thread(self._raw_fetcher, ticker, include_history),
            timeout=self._timeout_seconds,
        )

    async def _fetch_bundle(self, ticker: str, peers: list[str]) -> FundamentalsData:
        metrics, history = await self._fetch_one(ticker, include_history=True)
        peer_results = await asyncio.gather(
            *(self._fetch_one(symbol, include_history=False) for symbol in peers),
            return_exceptions=True,
        )

        valid_peers: list[FundamentalsMetrics] = []
        for symbol, res in zip(peers, peer_results, strict=True):
            if isinstance(res, Exception):
                logger.warning("Peer fetch failed for '%s': %s", symbol, res)
            else:
                valid_peers.append(res[0])

        return FundamentalsData(
            ticker=ticker,
            metrics=metrics,
            peers=valid_peers,
            peer_medians=compute_peer_medians(valid_peers),
            price_history_1y=history,
        )

    async def get_fundamentals(
        self,
        ticker: str,
        peer_tickers: list[str] | None = None,
    ) -> tuple[FundamentalsData | None, SourceStatus]:
        """Fetch target fundamentals, 1Y history, and peer medians with graceful degradation."""
        norm_ticker = normalize_ticker(ticker)
        peers = sorted(
            {normalize_ticker(p) for p in (peer_tickers or []) if p and p.strip()} - {norm_ticker}
        )
        key_part = f"{norm_ticker}__{'_'.join(peers)}" if peers else norm_ticker
        cache_key = make_cache_key("yfinance_fundamentals", key_part)

        try:
            data = await self._cache.get(cache_key, FundamentalsData) if self._cache else None
            if data is None:
                data = await self._fetch_bundle(norm_ticker, peers)
                # Do not cache degraded responses where all requested peer fetches failed.
                if self._cache is not None and (not peers or data.peers):
                    await self._cache.set(
                        cache_key,
                        data,
                        ttl_seconds=get_settings().cache_ttl_fundamentals_seconds,
                        value_type=FundamentalsData,
                    )
        except Exception as exc:
            logger.warning("yfinance fetch failed for '%s': %s", norm_ticker, exc)
            return None, SourceStatus(
                source="yfinance",
                ticker=norm_ticker,
                status="failed",
                error_message=str(exc) or type(exc).__name__,
            )

        if peers and not data.peers:
            return data, SourceStatus(
                source="yfinance",
                ticker=norm_ticker,
                status="degraded",
                error_message=f"Target metrics loaded, but all peer fetches failed: {', '.join(peers)}",
            )

        return data, SourceStatus(source="yfinance", ticker=norm_ticker, status="ok")

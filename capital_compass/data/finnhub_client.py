"""Async Finnhub client for sector peers and recent company news."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import httpx

from capital_compass.config import DataMode, get_settings
from capital_compass.data.cache import RedisCache
from capital_compass.data.snapshots import SnapshotNotFoundError, SnapshotStore, get_or_fetch
from capital_compass.schemas import NewsArticle, SourceStatus, normalize_ticker

logger = logging.getLogger(__name__)

FINNHUB_BASE_URL = "https://finnhub.io/api/v1"
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _parse_news(ticker: str, raw_items: Any, max_articles: int) -> list[NewsArticle]:
    """Normalize raw Finnhub company-news JSON into deduplicated, newest-first models."""
    if not isinstance(raw_items, list):
        return []

    articles: list[NewsArticle] = []
    seen_urls: set[str] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        headline = str(item.get("headline") or "").strip()
        url = str(item.get("url") or "").strip()
        if not headline or not url or url in seen_urls:
            continue
        try:
            published_at = datetime.fromtimestamp(int(item["datetime"]), tz=UTC)
        except (KeyError, TypeError, ValueError, OSError):
            continue

        seen_urls.add(url)
        articles.append(
            NewsArticle(
                ticker=ticker,
                headline=headline,
                summary=str(item.get("summary") or "").strip(),
                source=str(item.get("source") or "").strip(),
                url=url,
                published_at=published_at,
            )
        )

    articles.sort(key=lambda a: a.published_at, reverse=True)
    return articles[:max_articles]


class FinnhubClient:
    """Async HTTP client for Finnhub ``/stock/peers`` and ``/company-news``."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        cache: RedisCache | None = None,
        snapshot_store: SnapshotStore | None = None,
        mode: DataMode | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        backoff_base: float = 0.5,
    ) -> None:
        self._api_key = api_key
        self._cache = cache
        self._snapshot_store = snapshot_store
        self._mode = mode
        self._client = client
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._backoff_base = backoff_base

    async def get_peers(self, ticker: str, *, max_peers: int = 5) -> tuple[list[str], SourceStatus]:
        """Fetch suggested sector peers, degrading gracefully on API failures."""
        norm_ticker = normalize_ticker(ticker)

        async def fetch() -> list[str]:
            raw = await self._get_json("/stock/peers", {"symbol": norm_ticker})
            if not isinstance(raw, list):
                raise RuntimeError(f"Unexpected peers payload: {type(raw).__name__}")
            peers = [normalize_ticker(s) for s in raw if isinstance(s, str) and s.strip()]
            return list(dict.fromkeys(p for p in peers if p != norm_ticker))[:max_peers]

        return await self._cached_fetch(
            "finnhub_peers", norm_ticker, list[str], get_settings().cache_ttl_fundamentals_seconds, fetch
        )

    async def get_news(
        self,
        ticker: str,
        *,
        lookback_days: int = 30,
        max_articles: int = 15,
        as_of: date | None = None,
    ) -> tuple[list[NewsArticle], SourceStatus]:
        """Fetch recent company news articles, degrading gracefully on failures."""
        norm_ticker = normalize_ticker(ticker)
        end_date = as_of or datetime.now(UTC).date()
        start_date = end_date - timedelta(days=lookback_days)

        async def fetch() -> list[NewsArticle]:
            raw = await self._get_json(
                "/company-news",
                {"symbol": norm_ticker, "from": start_date.isoformat(), "to": end_date.isoformat()},
            )
            return _parse_news(norm_ticker, raw, max_articles)

        return await self._cached_fetch(
            "finnhub_news", norm_ticker, list[NewsArticle], get_settings().cache_ttl_news_seconds, fetch
        )

    async def _cached_fetch(
        self,
        source: Literal["finnhub_peers", "finnhub_news"],
        ticker: str,
        value_type: Any,
        ttl_seconds: int,
        fetcher: Callable[[], Awaitable[Any]],
    ) -> tuple[list[Any], SourceStatus]:
        """Run ``get_or_fetch`` and turn live errors into a degraded SourceStatus."""
        try:
            data = await get_or_fetch(
                namespace=source,
                key=ticker,
                value_type=value_type,
                fetcher=fetcher,
                ttl_seconds=ttl_seconds,
                mode=self._mode,
                cache=self._cache,
                snapshot_store=self._snapshot_store,
            )
        except SnapshotNotFoundError:
            raise
        except Exception as exc:
            logger.warning("%s fetch degraded for '%s': %s", source, ticker, exc)
            return [], SourceStatus(source=source, ticker=ticker, status="degraded", error_message=str(exc))
        return data, SourceStatus(source=source, ticker=ticker, status="ok")

    async def _get_json(self, path: str, params: dict[str, Any]) -> Any:
        """GET JSON from Finnhub, retrying transient 429/5xx/network errors."""
        secret = get_settings().finnhub_api_key
        token = (self._api_key or (secret.get_secret_value() if secret else "")).strip()
        if not token:
            raise RuntimeError("FINNHUB_API_KEY is not configured in .env.")

        url = f"{FINNHUB_BASE_URL}{path}"
        query = {**params, "token": token}
        client = self._client or httpx.AsyncClient(timeout=self._timeout_seconds)

        try:
            for attempt in range(self._max_retries + 1):
                try:
                    resp = await client.get(url, params=query, timeout=self._timeout_seconds)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    if attempt == self._max_retries:
                        raise RuntimeError(f"Finnhub request failed for {path}: {exc}") from exc
                else:
                    if resp.status_code < 400:
                        return resp.json()
                    if resp.status_code not in _RETRYABLE_STATUS_CODES or attempt == self._max_retries:
                        raise RuntimeError(f"Finnhub HTTP {resp.status_code} for {path}: {resp.text[:200]}")

                if self._backoff_base > 0:
                    await asyncio.sleep(self._backoff_base * (2**attempt))

            raise RuntimeError(f"Finnhub request failed for {path}.")
        finally:
            if self._client is None:
                await client.aclose()

"""Async Finnhub client for sector peers and recent company news."""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import Any

import httpx

from capital_compass.config import DataMode, get_settings
from capital_compass.data.cache import RedisCache
from capital_compass.data.snapshots import SnapshotNotFoundError, SnapshotStore, get_or_fetch
from capital_compass.schemas import NewsArticle, SourceStatus, normalize_ticker

logger = logging.getLogger(__name__)

FINNHUB_BASE_URL = "https://finnhub.io/api/v1"
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class FinnhubAPIError(RuntimeError):
    """Raised when Finnhub returns an error or cannot be reached after retries."""


def _parse_news_articles(
    ticker: str,
    raw_items: Any,
    max_articles: int,
) -> list[NewsArticle]:
    """Normalize raw Finnhub company-news JSON into sorted NewsArticle models."""
    if not isinstance(raw_items, list):
        return []

    articles: list[NewsArticle] = []
    seen_urls: set[str] = set()

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        headline = str(item.get("headline") or "").strip()
        url = str(item.get("url") or "").strip()
        timestamp = item.get("datetime")
        if not headline or not url or url in seen_urls:
            continue
        try:
            published_at = datetime.fromtimestamp(int(timestamp), tz=UTC)
        except (TypeError, ValueError, OSError):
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

    articles.sort(key=lambda article: article.published_at, reverse=True)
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

    async def get_peers(
        self,
        ticker: str,
        *,
        max_peers: int = 5,
    ) -> tuple[list[str], SourceStatus]:
        """Fetch suggested sector peers, degrading gracefully on API failures."""
        norm_ticker = normalize_ticker(ticker)
        settings = get_settings()

        try:
            peers = await get_or_fetch(
                namespace="finnhub_peers",
                key=norm_ticker,
                value_type=list[str],
                fetcher=partial(self._fetch_peers_live, norm_ticker, max_peers),
                ttl_seconds=settings.cache_ttl_fundamentals_seconds,
                mode=self._mode,
                cache=self._cache,
                snapshot_store=self._snapshot_store,
            )
        except SnapshotNotFoundError:
            raise
        except Exception as exc:
            logger.warning("Finnhub peers fetch degraded for '%s': %s", norm_ticker, exc)
            return [], SourceStatus(
                source="finnhub_peers",
                ticker=norm_ticker,
                status="degraded",
                error_message=str(exc),
            )

        return peers, SourceStatus(source="finnhub_peers", ticker=norm_ticker, status="ok")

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
        settings = get_settings()
        end_date = as_of or datetime.now(UTC).date()
        start_date = end_date - timedelta(days=lookback_days)

        try:
            articles = await get_or_fetch(
                namespace="finnhub_news",
                key=norm_ticker,
                value_type=list[NewsArticle],
                fetcher=partial(
                    self._fetch_news_live,
                    norm_ticker,
                    start_date,
                    end_date,
                    max_articles,
                ),
                ttl_seconds=settings.cache_ttl_news_seconds,
                mode=self._mode,
                cache=self._cache,
                snapshot_store=self._snapshot_store,
            )
        except SnapshotNotFoundError:
            raise
        except Exception as exc:
            logger.warning("Finnhub news fetch degraded for '%s': %s", norm_ticker, exc)
            return [], SourceStatus(
                source="finnhub_news",
                ticker=norm_ticker,
                status="degraded",
                error_message=str(exc),
            )

        return articles, SourceStatus(source="finnhub_news", ticker=norm_ticker, status="ok")

    # -----------------------------------------------------------------------
    # Private live HTTP helpers
    # -----------------------------------------------------------------------

    def _resolve_api_key(self) -> str:
        if self._api_key and self._api_key.strip():
            return self._api_key.strip()
        secret = get_settings().finnhub_api_key
        if secret is None or not secret.get_secret_value().strip():
            raise FinnhubAPIError("FINNHUB_API_KEY is not configured in .env.")
        return secret.get_secret_value().strip()

    async def _fetch_peers_live(self, ticker: str, max_peers: int) -> list[str]:
        raw = await self._get_json("/stock/peers", {"symbol": ticker})
        if not isinstance(raw, list):
            raise FinnhubAPIError(f"Unexpected Finnhub peers payload type: {type(raw).__name__}")

        seen: set[str] = set()
        peers: list[str] = []
        for entry in raw:
            if not isinstance(entry, str) or not entry.strip():
                continue
            symbol = normalize_ticker(entry)
            if symbol == ticker or symbol in seen:
                continue
            seen.add(symbol)
            peers.append(symbol)
            if len(peers) >= max_peers:
                break
        return peers

    async def _fetch_news_live(
        self,
        ticker: str,
        start_date: date,
        end_date: date,
        max_articles: int,
    ) -> list[NewsArticle]:
        raw = await self._get_json(
            "/company-news",
            {
                "symbol": ticker,
                "from": start_date.isoformat(),
                "to": end_date.isoformat(),
            },
        )
        return _parse_news_articles(ticker, raw, max_articles=max_articles)

    async def _get_json(self, path: str, params: dict[str, Any]) -> Any:
        """Execute a Finnhub GET request with retries on transient errors."""
        url = f"{FINNHUB_BASE_URL}{path}"
        request_params = {**params, "token": self._resolve_api_key()}
        owns_client = self._client is None
        http_client = self._client or httpx.AsyncClient(timeout=self._timeout_seconds)

        last_error: Exception | None = None
        try:
            for attempt in range(self._max_retries + 1):
                try:
                    response = await http_client.get(
                        url,
                        params=request_params,
                        timeout=self._timeout_seconds,
                    )
                    if response.status_code in _RETRYABLE_STATUS_CODES:
                        raise FinnhubAPIError(
                            f"Finnhub returned retryable HTTP {response.status_code} for {path}."
                        )
                    if response.status_code >= 400:
                        # Fail fast on permanent client errors (e.g., 401 invalid API key).
                        raise FinnhubAPIError(
                            f"Finnhub returned HTTP {response.status_code} for {path}: {response.text[:200]}"
                        )
                    return response.json()
                except (httpx.TimeoutException, httpx.TransportError, FinnhubAPIError) as exc:
                    last_error = exc
                    is_retryable = not isinstance(exc, FinnhubAPIError) or "retryable HTTP" in str(exc)
                    if not is_retryable or attempt >= self._max_retries:
                        break
                    delay = self._backoff_base * (2**attempt)
                    if delay > 0:
                        await asyncio.sleep(delay)
        finally:
            if owns_client:
                await http_client.aclose()

        raise FinnhubAPIError(str(last_error) if last_error else f"Finnhub request failed for {path}.")

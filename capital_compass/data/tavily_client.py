"""Async Tavily web search client (via langchain-tavily) + bounded LangChain tool."""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal

from langchain_core.tools import BaseTool, tool
from langchain_tavily import TavilySearch
from langchain_tavily._utilities import TavilySearchAPIWrapper
from pydantic import SecretStr

from capital_compass.config import DataMode, get_settings
from capital_compass.data.cache import RedisCache
from capital_compass.data.evidence_store import (
    format_evidence_for_prompt,
    register_web_evidence,
)
from capital_compass.data.snapshots import SnapshotNotFoundError, SnapshotStore, get_or_fetch
from capital_compass.schemas import (
    EvidenceItem,
    SourceStatus,
    WebSearchResult,
    normalize_ticker,
)

logger = logging.getLogger(__name__)

TavilyTopic = Literal["general", "news", "finance"]
TavilyDepth = Literal["basic", "advanced"]


class TavilyAPIError(RuntimeError):
    """Raised when the Tavily search tool fails or returns an invalid payload."""


def _query_key(ticker: str, query: str) -> str:
    """Build a compact, collision-free cache/snapshot key for a ticker + query."""
    normalized_query = " ".join(query.strip().lower().split())
    digest = hashlib.sha256(normalized_query.encode("utf-8")).hexdigest()[:12]
    return f"{ticker}_{digest}"


def _parse_published_at(value: Any) -> datetime | None:
    """Parse optional ISO date/datetime strings returned by Tavily."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _parse_tavily_results(
    query: str,
    raw_response: Any,
    max_results: int,
) -> list[WebSearchResult]:
    """Normalize raw ``TavilySearch.ainvoke`` output into typed WebSearchResult models."""
    if isinstance(raw_response, dict):
        if raw_response.get("error"):
            raise TavilyAPIError(str(raw_response["error"]))
        raw_items = raw_response.get("results", [])
    elif isinstance(raw_response, list):
        raw_items = raw_response
    else:
        raise TavilyAPIError(f"Unexpected Tavily response type: {type(raw_response).__name__}")

    if not isinstance(raw_items, list):
        return []

    results: list[WebSearchResult] = []
    seen_urls: set[str] = set()

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        content = str(item.get("content") or "").strip()
        if not url or not (title or content) or url in seen_urls:
            continue

        seen_urls.add(url)
        score_raw = item.get("score")
        score = float(score_raw) if isinstance(score_raw, (int, float)) and not isinstance(score_raw, bool) else None

        results.append(
            WebSearchResult(
                query=query,
                title=title or url,
                url=url,
                content=content,
                score=score,
                published_at=_parse_published_at(item.get("published_date")),
            )
        )
        if len(results) >= max_results:
            break

    return results


class TavilyClient:
    """Async web search client backed by LangChain's official ``TavilySearch`` tool."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        cache: RedisCache | None = None,
        snapshot_store: SnapshotStore | None = None,
        mode: DataMode | None = None,
        max_results: int = 5,
        topic: TavilyTopic = "finance",
        search_depth: TavilyDepth = "basic",
        timeout_seconds: float = 15.0,
        search_tool: Any | None = None,
    ) -> None:
        self._api_key = api_key
        self._cache = cache
        self._snapshot_store = snapshot_store
        self._mode = mode
        self._max_results = max_results
        self._topic = topic
        self._search_depth = search_depth
        self._timeout_seconds = timeout_seconds
        self._search_tool = search_tool

    async def search(
        self,
        ticker: str,
        query: str,
        *,
        max_results: int | None = None,
        topic: TavilyTopic | None = None,
    ) -> tuple[list[WebSearchResult], SourceStatus]:
        """Run a cached/snapshot-aware web search, degrading gracefully on errors."""
        norm_ticker = normalize_ticker(ticker)
        cleaned_query = query.strip()
        if not cleaned_query:
            return [], SourceStatus(
                source="tavily",
                ticker=norm_ticker,
                status="degraded",
                error_message="Search query cannot be empty.",
            )

        limit = max_results or self._max_results
        active_topic = topic or self._topic
        settings = get_settings()

        try:
            results = await get_or_fetch(
                namespace="tavily_web",
                key=_query_key(norm_ticker, cleaned_query),
                value_type=list[WebSearchResult],
                fetcher=partial(self._search_live, cleaned_query, limit, active_topic),
                ttl_seconds=settings.cache_ttl_web_seconds,
                mode=self._mode,
                cache=self._cache,
                snapshot_store=self._snapshot_store,
            )
        except SnapshotNotFoundError:
            raise
        except Exception as exc:
            logger.warning("Tavily search degraded for '%s' (%s): %s", norm_ticker, cleaned_query, exc)
            return [], SourceStatus(
                source="tavily",
                ticker=norm_ticker,
                status="degraded",
                error_message=str(exc),
            )

        return results, SourceStatus(source="tavily", ticker=norm_ticker, status="ok")

    def build_bounded_search_tool(
        self,
        ticker: str,
        evidence_store: dict[str, EvidenceItem],
        status_log: list[SourceStatus],
        *,
        max_calls: int = 3,
    ) -> BaseTool:
        """Create a LangChain ``@tool`` with a hard search budget & auto Evidence registration.

        Used by the Stage 2 Web Research agent so every search is:
        1. Capped deterministically in Python at ``max_calls`` (default 3).
        2. Cached in Redis / replayed from Snapshots.
        3. Automatically registered into ``evidence_store`` as ``WEB-{TICKER}-XX``.
        """
        norm_ticker = normalize_ticker(ticker)
        calls_used = 0

        @tool("web_search")
        async def web_search(query: str) -> str:
            """Search the web for recent analyst consensus, upgrades/downgrades,
            earnings takeaways, or forward-looking risks for the target stock.
            Returns grounded snippets prefixed with Evidence IDs to cite.
            """
            nonlocal calls_used
            if calls_used >= max_calls:
                return (
                    f"Search budget reached ({max_calls}/{max_calls} searches used). "
                    "Do not call web_search again; synthesize your brief from existing Evidence IDs."
                )

            calls_used += 1
            results, status = await self.search(norm_ticker, query)
            status_log.append(status)

            if status.status != "ok":
                return f"Web search degraded ({status.error_message}). Proceed with available evidence."

            if not results:
                return f"No web results found for query: '{query}'."

            new_items = register_web_evidence(
                norm_ticker,
                results,
                existing_store=evidence_store,
            )
            evidence_store.update(new_items)
            return format_evidence_for_prompt(new_items)

        return web_search

    # -----------------------------------------------------------------------
    # Private live LangChain TavilySearch helpers
    # -----------------------------------------------------------------------

    def _resolve_api_key(self) -> str:
        if self._api_key and self._api_key.strip():
            return self._api_key.strip()
        secret = get_settings().tavily_api_key
        if secret is None or not secret.get_secret_value().strip():
            raise TavilyAPIError("TAVILY_API_KEY is not configured in .env.")
        return secret.get_secret_value().strip()

    def _get_search_tool(self, max_results: int, topic: TavilyTopic) -> Any:
        if self._search_tool is not None:
            return self._search_tool

        wrapper = TavilySearchAPIWrapper(tavily_api_key=SecretStr(self._resolve_api_key()))
        return TavilySearch(
            api_wrapper=wrapper,
            max_results=max_results,
            topic=topic,
            search_depth=self._search_depth,
        )

    async def _search_live(
        self,
        query: str,
        max_results: int,
        topic: TavilyTopic,
    ) -> list[WebSearchResult]:
        search_tool = self._get_search_tool(max_results=max_results, topic=topic)
        raw_response = await asyncio.wait_for(
            search_tool.ainvoke({"query": query}),
            timeout=self._timeout_seconds,
        )
        return _parse_tavily_results(query, raw_response, max_results=max_results)

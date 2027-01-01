"""Async Tavily web search client (via langchain-tavily) + bounded LangChain tool."""

import asyncio
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import logging
from typing import Any

from langchain_core.tools import BaseTool, tool
from langchain_tavily import TavilySearch

from capital_compass.config import get_settings
from capital_compass.data.cache import RedisCache, make_cache_key
from capital_compass.data.evidence_store import format_evidence_for_prompt, register_web_evidence
from capital_compass.schemas import EvidenceItem, SourceStatus, WebSearchResult, normalize_ticker

logger = logging.getLogger(__name__)


class TavilyAPIError(RuntimeError):
    """Raised when the Tavily search tool fails or returns an invalid payload."""


def _parse_published_at(value: Any) -> datetime | None:
    """Parse ISO-8601 or RFC 2822 timestamps returned by Tavily into UTC datetimes."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _parse_results(query: str, raw: Any, max_results: int) -> list[WebSearchResult]:
    # langchain-tavily returns a string message (via handle_tool_error) when 0 results match.
    if isinstance(raw, str) and raw.startswith("No search results found"):
        return []
    if not isinstance(raw, dict):
        raise TavilyAPIError(f"Unexpected Tavily response type: {type(raw).__name__}")
    if raw.get("error"):
        raise TavilyAPIError(str(raw["error"]))

    results: list[WebSearchResult] = []
    seen_urls: set[str] = set()
    for item in raw.get("results") or []:
        url = (item.get("url") or "").strip()
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        results.append(
            WebSearchResult(
                query=query,
                title=(item.get("title") or url).strip(),
                url=url,
                content=(item.get("content") or "").strip(),
                score=item.get("score"),
                published_at=_parse_published_at(item.get("published_date")),
            )
        )
        if len(results) >= max_results:
            break
    return results


class TavilyClient:
    """Async web search client backed by LangChain's `TavilySearch` tool."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        cache: RedisCache | None = None,
        max_results: int = 5,
        topic: str = "finance",
        search_depth: str = "basic",
        timeout_seconds: float = 15.0,
        search_tool: Any | None = None,
    ) -> None:
        self._api_key = api_key
        self._cache = cache
        self._max_results = max_results
        self._topic = topic
        self._search_depth = search_depth
        self._timeout_seconds = timeout_seconds
        self._search_tool = search_tool

    def _build_search_tool(self, max_results: int, topic: str) -> Any:
        if self._search_tool is not None:
            return self._search_tool

        secret = get_settings().tavily_api_key
        api_key = (self._api_key or (secret.get_secret_value() if secret else "")).strip()
        if not api_key:
            raise TavilyAPIError("TAVILY_API_KEY is not configured in .env.")

        return TavilySearch(
            tavily_api_key=api_key,
            max_results=max_results,
            topic=topic,
            search_depth=self._search_depth,
        )

    async def search(
        self,
        ticker: str,
        query: str,
        *,
        max_results: int | None = None,
        topic: str | None = None,
    ) -> tuple[list[WebSearchResult], SourceStatus]:
        """Run a Redis-cached web search, degrading gracefully on errors."""
        norm_ticker = normalize_ticker(ticker)
        cleaned_query = " ".join(query.split())
        if not cleaned_query:
            return [], SourceStatus(
                source="tavily", ticker=norm_ticker, status="degraded", error_message="Search query cannot be empty."
            )

        limit = max_results or self._max_results
        active_topic = topic or self._topic
        cache_key = make_cache_key("tavily_web", norm_ticker, cleaned_query.lower())

        async def fetch_live() -> list[WebSearchResult]:
            lc_tool = self._build_search_tool(limit, active_topic)
            raw = await asyncio.wait_for(
                lc_tool.ainvoke({"query": cleaned_query}),
                timeout=self._timeout_seconds,
            )
            return _parse_results(cleaned_query, raw, limit)

        try:
            if self._cache is not None:
                results = await self._cache.get_or_set(
                    cache_key,
                    list[WebSearchResult],
                    get_settings().cache_ttl_web_seconds,
                    fetch_live,
                )
            else:
                results = await fetch_live()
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
        """Create a LangChain `@tool` capped at `max_calls` that registers WEB evidence."""
        norm_ticker = normalize_ticker(ticker)
        calls_used = 0

        @tool("web_search")
        async def web_search(query: str) -> str:
            """Search the web for analyst consensus, upgrades/downgrades, earnings takeaways,
            or forward-looking risks for the target stock. Returns snippets with Evidence IDs.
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

            new_items = register_web_evidence(norm_ticker, results, existing_store=evidence_store)
            evidence_store.update(new_items)
            return format_evidence_for_prompt(new_items)

        return web_search

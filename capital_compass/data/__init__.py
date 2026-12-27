"""Async data access layer: Redis TTL cache, frozen snapshots, market clients, and Evidence Store."""

from capital_compass.data.cache import RedisCache, make_cache_key
from capital_compass.data.evidence_store import (
    format_evidence_for_prompt,
    next_evidence_index,
    register_fundamentals_evidence,
    register_news_evidence,
    register_web_evidence,
)
from capital_compass.data.finnhub_client import FinnhubAPIError, FinnhubClient
from capital_compass.data.snapshots import (
    SnapshotNotFoundError,
    SnapshotStore,
    get_or_fetch,
)
from capital_compass.data.tavily_client import TavilyAPIError, TavilyClient
from capital_compass.data.yfinance_client import (
    PEER_MEDIAN_FIELDS,
    YFinanceClient,
    compute_one_year_return,
    compute_peer_medians,
    extract_fundamentals_metrics,
)

__all__ = [
    "FinnhubAPIError",
    "FinnhubClient",
    "PEER_MEDIAN_FIELDS",
    "RedisCache",
    "SnapshotNotFoundError",
    "SnapshotStore",
    "TavilyAPIError",
    "TavilyClient",
    "YFinanceClient",
    "compute_one_year_return",
    "compute_peer_medians",
    "extract_fundamentals_metrics",
    "format_evidence_for_prompt",
    "get_or_fetch",
    "make_cache_key",
    "next_evidence_index",
    "register_fundamentals_evidence",
    "register_news_evidence",
    "register_web_evidence",
]

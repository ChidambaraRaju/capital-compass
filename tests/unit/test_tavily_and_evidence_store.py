"""Unit tests for Batch 2.4 Evidence Store helpers and TavilyClient."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from capital_compass.data import (
    RedisCache,
    SnapshotStore,
    TavilyClient,
    format_evidence_for_prompt,
    register_fundamentals_evidence,
    register_news_evidence,
    register_web_evidence,
)
from capital_compass.schemas import (
    EvidenceItem,
    FundamentalsData,
    FundamentalsMetrics,
    NewsArticle,
    PeerComparison,
    PricePoint,
    SourceStatus,
    WebSearchResult,
)


class FakeAsyncRedis:
    """In-memory async Redis stand-in for offline tests."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        return True


class FakeTavilyTool:
    """Stand-in for ``langchain_tavily.TavilySearch`` supporting ``ainvoke``."""

    def __init__(self, responses: dict[str, Any] | None = None, fail_with: Exception | None = None) -> None:
        self.responses = responses or {}
        self.fail_with = fail_with
        self.queries_called: list[str] = []

    async def ainvoke(self, payload: dict[str, Any]) -> Any:
        query = payload["query"]
        self.queries_called.append(query)
        if self.fail_with is not None:
            raise self.fail_with
        return self.responses.get(query, {"query": query, "results": []})


def test_register_fundamentals_and_peer_evidence_ids() -> None:
    data = FundamentalsData(
        ticker="nvda",
        metrics=FundamentalsMetrics(
            ticker="NVDA",
            current_price=140.0,
            market_cap=3_400_000_000_000,
            pe_ratio=45.2,
            gross_margin=0.73,
        ),
        peer_comparison=PeerComparison(
            ticker="NVDA",
            peers=[
                FundamentalsMetrics(ticker="AMD", pe_ratio=38.0),
                FundamentalsMetrics(ticker="AVGO", pe_ratio=32.0),
            ],
            peer_medians={"pe_ratio": 35.0, "gross_margin": 0.60},
        ),
        price_history_1y=[
            PricePoint(date="2025-12-26", open=100, high=101, low=99, close=100.0, volume=10),
            PricePoint(date="2026-12-26", open=139, high=141, low=138, close=140.0, volume=10),
        ],
    )

    items = register_fundamentals_evidence(data)

    assert items["FIN-NVDA-PE"].numeric_value == 45.2
    assert items["FIN-NVDA-PE"].metric_key == "pe_ratio"
    assert "45.20x" in items["FIN-NVDA-PE"].content
    assert "3.40T" in items["FIN-NVDA-MCAP"].content
    assert items["FIN-NVDA-GROSS-MARGIN"].numeric_value == 0.73
    assert "73.00%" in items["FIN-NVDA-GROSS-MARGIN"].content

    # Deterministic 1Y return card
    assert items["FIN-NVDA-1Y-RETURN"].numeric_value == 0.4
    assert "40.00%" in items["FIN-NVDA-1Y-RETURN"].content

    # Peer median cards
    assert items["PEER-NVDA-MEDIAN-PE"].numeric_value == 35.0
    assert items["PEER-NVDA-MEDIAN-PE"].metric_key == "peer_median_pe_ratio"
    assert "AMD, AVGO" in items["PEER-NVDA-MEDIAN-PE"].content


def test_register_news_and_web_evidence_continuation() -> None:
    articles = [
        NewsArticle(
            ticker="nvda",
            headline="NVIDIA expands AI cluster deals",
            summary="New cloud contracts announced.",
            source="Reuters",
            url="https://example.com/news/1",
            published_at=datetime(2026, 12, 20, tzinfo=UTC),
        )
    ]
    news_items = register_news_evidence("nvda", articles)
    assert list(news_items.keys()) == ["NEWS-NVDA-01"]
    assert "[Reuters | 2026-12-20]" in news_items["NEWS-NVDA-01"].content

    # Sequential web registration continues numbering automatically across searches.
    store: dict[str, EvidenceItem] = {}
    batch1 = register_web_evidence(
        "nvda",
        [
            WebSearchResult(
                query="NVDA analyst consensus",
                title="Consensus Strong Buy",
                url="https://example.com/w1",
                content="Most analysts rate NVDA a Buy.",
            )
        ],
        existing_store=store,
    )
    store.update(batch1)
    batch2 = register_web_evidence(
        "nvda",
        [
            WebSearchResult(
                query="NVDA export risk",
                title="Export Controls Update",
                url="https://example.com/w2",
                content="New licensing rules under review.",
            )
        ],
        existing_store=store,
    )
    store.update(batch2)

    assert sorted(store.keys()) == ["WEB-NVDA-01", "WEB-NVDA-02"]
    rendered = format_evidence_for_prompt(store)
    assert "[WEB-NVDA-01]" in rendered
    assert "[WEB-NVDA-02]" in rendered


async def test_tavily_client_caches_replays_and_degrades(tmp_path: Path) -> None:
    fake_tool = FakeTavilyTool(
        responses={
            "NVDA analyst consensus": {
                "query": "NVDA analyst consensus",
                "results": [
                    {
                        "title": "Wall Street Consensus on NVDA",
                        "url": "https://example.com/consensus",
                        "content": "Average price target sits at $165.",
                        "score": 0.91,
                    },
                    {
                        # Duplicate URL should be deduplicated
                        "title": "Duplicate",
                        "url": "https://example.com/consensus",
                        "content": "Duplicate snippet",
                    },
                ],
            }
        }
    )

    cache = RedisCache(client=FakeAsyncRedis())
    client = TavilyClient(cache=cache, mode="live", search_tool=fake_tool)

    results, status = await client.search("nvda", "NVDA analyst consensus")
    assert status.status == "ok"
    assert len(results) == 1
    assert results[0].title == "Wall Street Consensus on NVDA"
    assert results[0].score == 0.91

    # Second identical search (even with extra spaces/casing) hits Redis cache.
    cached_results, cached_status = await client.search("NVDA", "  nvda   ANALYST consensus ")
    assert cached_status.status == "ok"
    assert cached_results == results
    assert len(fake_tool.queries_called) == 1

    # Record -> Replay works offline without invoking Tavily.
    store = SnapshotStore(base_dir=tmp_path)
    record_client = TavilyClient(snapshot_store=store, mode="record", search_tool=fake_tool)
    recorded, rec_status = await record_client.search("NVDA", "NVDA analyst consensus")
    assert rec_status.status == "ok"

    replay_client = TavilyClient(snapshot_store=store, mode="replay")
    replayed, rep_status = await replay_client.search("NVDA", "NVDA analyst consensus")
    assert rep_status.status == "ok"
    assert replayed == recorded

    # Provider error degrades gracefully instead of raising.
    broken_client = TavilyClient(
        mode="live",
        search_tool=FakeTavilyTool(fail_with=RuntimeError("Tavily 503")),
    )
    degraded_results, degraded_status = await broken_client.search("NVDA", "NVDA risks")
    assert degraded_results == []
    assert degraded_status.status == "degraded"
    assert "503" in (degraded_status.error_message or "")

    # Timeout degrades gracefully.
    class SlowTavilyTool:
        async def ainvoke(self, payload: dict[str, Any]) -> Any:
            await asyncio.sleep(0.2)
            return {"results": []}

    slow_client = TavilyClient(mode="live", timeout_seconds=0.05, search_tool=SlowTavilyTool())
    timeout_results, timeout_status = await slow_client.search("NVDA", "NVDA risks")
    assert timeout_results == []
    assert timeout_status.status == "degraded"


async def test_bounded_langchain_search_tool_enforces_max_calls_and_registers_evidence() -> None:
    fake_tool = FakeTavilyTool(
        responses={
            "q1": {
                "results": [
                    {"title": "Result 1", "url": "https://example.com/1", "content": "Snippet 1"}
                ]
            },
            "q2": {
                "results": [
                    {"title": "Result 2", "url": "https://example.com/2", "content": "Snippet 2"}
                ]
            },
        }
    )

    client = TavilyClient(mode="live", search_tool=fake_tool)
    evidence_store: dict[str, EvidenceItem] = {}
    status_log: list[SourceStatus] = []

    lc_tool = client.build_bounded_search_tool(
        "nvda",
        evidence_store=evidence_store,
        status_log=status_log,
        max_calls=2,
    )

    out1 = await lc_tool.ainvoke({"query": "q1"})
    out2 = await lc_tool.ainvoke({"query": "q2"})
    out3 = await lc_tool.ainvoke({"query": "q3"})  # exceeds max_calls=2

    assert "[WEB-NVDA-01]" in out1
    assert "[WEB-NVDA-02]" in out2
    assert "Search budget reached (2/2" in out3
    assert sorted(evidence_store.keys()) == ["WEB-NVDA-01", "WEB-NVDA-02"]
    assert len(fake_tool.queries_called) == 2
    assert len(status_log) == 2

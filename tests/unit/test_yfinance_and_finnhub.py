"""Unit tests for Batch 2.3 YFinanceClient and FinnhubClient."""

import time
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from capital_compass.data import (
    FinnhubClient,
    RedisCache,
    SnapshotStore,
    YFinanceClient,
    compute_one_year_return,
    compute_peer_medians,
    extract_fundamentals_metrics,
)
from capital_compass.schemas import FundamentalsMetrics, PricePoint


class FakeAsyncRedis:
    """In-memory async Redis stand-in for offline client unit tests."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        return True


def test_extract_fundamentals_metrics_handles_normal_and_invalid_values() -> None:
    raw_info = {
        "shortName": "NVIDIA Corporation",
        "sector": "Technology",
        "regularMarketPrice": 138.5,
        "marketCap": 3_400_000_000_000,
        "trailingPE": 45.2,
        "forwardPE": float("nan"),  # should normalize to None
        "grossMargins": 0.73,
        "revenueGrowth": 0.94,
        "debtToEquity": float("inf"),  # should normalize to None
        "returnOnEquity": True,  # booleans must not be coerced to 1.0
    }
    metrics = extract_fundamentals_metrics("nvda", raw_info)

    assert metrics.ticker == "NVDA"
    assert metrics.company_name == "NVIDIA Corporation"
    assert metrics.current_price == 138.5
    assert metrics.pe_ratio == 45.2
    assert metrics.forward_pe is None
    assert metrics.debt_to_equity is None
    assert metrics.return_on_equity is None
    assert metrics.gross_margin == 0.73


def test_compute_peer_medians_ignores_missing_values() -> None:
    peers = [
        FundamentalsMetrics(ticker="AMD", pe_ratio=40.0, gross_margin=0.52, debt_to_equity=10.0),
        FundamentalsMetrics(ticker="INTC", pe_ratio=None, gross_margin=0.40, debt_to_equity=45.0),
        FundamentalsMetrics(ticker="AVGO", pe_ratio=30.0, gross_margin=0.68, debt_to_equity=None),
    ]
    medians = compute_peer_medians(peers)

    # Even number of valid values -> average of middle two: (30 + 40) / 2 = 35.0
    assert medians["pe_ratio"] == 35.0
    # Odd number of valid values -> middle value: 0.52
    assert medians["gross_margin"] == 0.52
    assert medians["debt_to_equity"] == 27.5
    assert "forward_pe" not in medians


def test_compute_one_year_return() -> None:
    history = [
        PricePoint(date="2025-12-26", open=100, high=102, low=99, close=100.0, volume=1000),
        PricePoint(date="2026-12-26", open=130, high=136, low=129, close=135.0, volume=1200),
    ]
    assert compute_one_year_return(history) == 0.35
    assert compute_one_year_return(history[:1]) is None


async def test_yfinance_client_caches_and_replays_fundamentals(tmp_path: Path) -> None:
    sample_data = {
        "NVDA": (
            FundamentalsMetrics(ticker="NVDA", pe_ratio=45.0, gross_margin=0.73),
            [
                PricePoint(date="2025-12-26", open=100, high=101, low=99, close=100, volume=10),
                PricePoint(date="2026-12-26", open=140, high=141, low=139, close=140, volume=10),
            ],
        ),
        "AMD": (FundamentalsMetrics(ticker="AMD", pe_ratio=38.0, gross_margin=0.52), []),
        "AVGO": (FundamentalsMetrics(ticker="AVGO", pe_ratio=32.0, gross_margin=0.68), []),
    }
    calls: list[str] = []

    def fake_raw_fetcher(symbol: str, include_history: bool) -> tuple[FundamentalsMetrics, list[PricePoint]]:
        calls.append(symbol)
        return sample_data[symbol]

    cache = RedisCache(client=FakeAsyncRedis())
    live_client = YFinanceClient(cache=cache, mode="live", raw_fetcher=fake_raw_fetcher)

    data, status = await live_client.get_fundamentals("nvda", peer_tickers=["amd", "NVDA", "avgo"])
    assert status.status == "ok"
    assert data is not None
    assert data.ticker == "NVDA"
    assert len(data.price_history_1y) == 2
    assert data.peer_comparison is not None
    assert data.peer_comparison.peer_medians == {"pe_ratio": 35.0, "gross_margin": 0.6}
    assert sorted(calls) == ["AMD", "AVGO", "NVDA"]

    # Second call with the same peers hits Redis cache without invoking raw_fetcher.
    calls.clear()
    cached_data, cached_status = await live_client.get_fundamentals("NVDA", peer_tickers=["AVGO", "AMD"])
    assert cached_status.status == "ok"
    assert cached_data == data
    assert calls == []

    # Verify record -> replay round-trip.
    store = SnapshotStore(base_dir=tmp_path)
    record_client = YFinanceClient(snapshot_store=store, mode="record", raw_fetcher=fake_raw_fetcher)
    recorded, rec_status = await record_client.get_fundamentals("NVDA", peer_tickers=["AMD", "AVGO"])
    assert rec_status.status == "ok"

    replay_client = YFinanceClient(
        snapshot_store=store,
        mode="replay",
        raw_fetcher=lambda s, h: (_ for _ in ()).throw(AssertionError("Must not call live fetcher")),
    )
    replayed, rep_status = await replay_client.get_fundamentals("NVDA", peer_tickers=["AMD", "AVGO"])
    assert rep_status.status == "ok"
    assert replayed == recorded


async def test_yfinance_client_degrades_gracefully_on_failures() -> None:
    def partial_peer_failure(symbol: str, include_history: bool) -> tuple[FundamentalsMetrics, list[PricePoint]]:
        if symbol == "BADPEER":
            raise RuntimeError("Yahoo 404")
        return FundamentalsMetrics(ticker=symbol, pe_ratio=40.0), []

    client = YFinanceClient(mode="live", raw_fetcher=partial_peer_failure)

    # 1 of 2 peers fails -> target + surviving peer succeed.
    data, status = await client.get_fundamentals("NVDA", peer_tickers=["AMD", "BADPEER"])
    assert status.status == "ok"
    assert data is not None
    assert data.peer_comparison is not None
    assert [p.ticker for p in data.peer_comparison.peers] == ["AMD"]

    # All requested peers fail -> target still returned, marked degraded.
    data_all_peers_fail, status_degraded = await client.get_fundamentals("NVDA", peer_tickers=["BADPEER"])
    assert data_all_peers_fail is not None
    assert status_degraded.status == "degraded"
    assert "BADPEER" in (status_degraded.error_message or "")

    # Target failure -> returns (None, status="failed") without crashing.
    failing_client = YFinanceClient(
        mode="live",
        raw_fetcher=lambda s, h: (_ for _ in ()).throw(ValueError("Ticker not found")),
    )
    failed_data, failed_status = await failing_client.get_fundamentals("ZZZZ")
    assert failed_data is None
    assert failed_status.status == "failed"

    # Timeout -> returns (None, status="failed") gracefully.
    def slow_fetcher(symbol: str, include_history: bool) -> tuple[FundamentalsMetrics, list[PricePoint]]:
        time.sleep(0.2)
        return FundamentalsMetrics(ticker=symbol), []

    slow_client = YFinanceClient(mode="live", timeout_seconds=0.05, raw_fetcher=slow_fetcher)
    timed_out_data, timed_out_status = await slow_client.get_fundamentals("NVDA")
    assert timed_out_data is None
    assert timed_out_status.status == "failed"


async def test_finnhub_client_get_peers_retries_and_filters_self() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, text="Rate limit exceeded")
        assert request.url.path == "/api/v1/stock/peers"
        return httpx.Response(200, json=["NVDA", "AMD", "INTC", "AVGO", "AMD", "QCOM", "TXN", "MU"])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_http:
        finnhub = FinnhubClient(api_key="test-key", mode="live", client=mock_http, backoff_base=0.0)
        peers, status = await finnhub.get_peers("nvda", max_peers=4)

    assert attempts == 2
    assert status.status == "ok"
    assert peers == ["AMD", "INTC", "AVGO", "QCOM"]


async def test_finnhub_client_get_peers_degrades_on_permanent_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="Invalid API key")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_http:
        finnhub = FinnhubClient(api_key="bad-key", mode="live", client=mock_http, backoff_base=0.0)
        peers, status = await finnhub.get_peers("NVDA")

    assert peers == []
    assert status.status == "degraded"
    assert "401" in (status.error_message or "")


async def test_finnhub_client_get_news_parses_sorts_and_replays(tmp_path: Path) -> None:
    older_ts = int(datetime(2026, 12, 10, 12, 0, tzinfo=UTC).timestamp())
    newer_ts = int(datetime(2026, 12, 20, 15, 30, tzinfo=UTC).timestamp())

    raw_payload = [
        {
            "headline": "Older Story",
            "summary": "Earlier update",
            "source": "Bloomberg",
            "url": "https://example.com/old",
            "datetime": older_ts,
        },
        {
            "headline": "Newer Story",
            "summary": "Latest catalyst",
            "source": "Reuters",
            "url": "https://example.com/new",
            "datetime": newer_ts,
        },
        {
            "headline": "Duplicate URL Story",
            "summary": "Should be deduplicated",
            "source": "Reuters",
            "url": "https://example.com/new",
            "datetime": newer_ts,
        },
        {
            "headline": "",  # malformed -> skipped
            "url": "https://example.com/bad",
            "datetime": newer_ts,
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/company-news"
        assert request.url.params["from"] == "2026-11-27"
        assert request.url.params["to"] == "2026-12-27"
        return httpx.Response(200, json=raw_payload)

    store = SnapshotStore(base_dir=tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_http:
        record_finnhub = FinnhubClient(
            api_key="test-key",
            snapshot_store=store,
            mode="record",
            client=mock_http,
            backoff_base=0.0,
        )
        articles, status = await record_finnhub.get_news(
            "nvda",
            lookback_days=30,
            as_of=date(2026, 12, 27),
        )

    assert status.status == "ok"
    assert [a.headline for a in articles] == ["Newer Story", "Older Story"]
    assert articles[0].ticker == "NVDA"

    # Replay works completely offline even without an API key or HTTP client.
    replay_finnhub = FinnhubClient(snapshot_store=store, mode="replay")
    replayed, replay_status = await replay_finnhub.get_news("NVDA")
    assert replay_status.status == "ok"
    assert replayed == articles

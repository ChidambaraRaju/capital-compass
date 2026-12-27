"""Unit tests for Batch 2.2 Redis TTL cache and Snapshot record/replay."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from capital_compass.data import (
    RedisCache,
    SnapshotNotFoundError,
    SnapshotStore,
    get_or_fetch,
    make_cache_key,
)
from capital_compass.schemas import FundamentalsMetrics, NewsArticle


class FakeAsyncRedis:
    """Tiny in-memory async Redis stand-in for offline unit tests."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        if ex is not None:
            self.ttls[key] = ex
        return True

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0

    async def ping(self) -> bool:
        return True


class BrokenAsyncRedis:
    """Simulates an unreachable Redis server to verify fail-open behavior."""

    async def get(self, key: str) -> str | None:
        raise RedisConnectionError("Redis connection refused")

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        raise RedisConnectionError("Redis connection refused")

    async def delete(self, key: str) -> int:
        raise RedisConnectionError("Redis connection refused")

    async def ping(self) -> bool:
        raise RedisConnectionError("Redis connection refused")


def test_make_cache_key_normalizes_parts() -> None:
    assert make_cache_key("fundamentals", "NVDA") == "cc:fundamentals:NVDA"
    assert make_cache_key("Web Search", "NVDA", "AI demand 2026") == "cc:web_search:NVDA:AI_demand_2026"


async def test_redis_cache_single_model_and_list_round_trip() -> None:
    fake = FakeAsyncRedis()
    cache = RedisCache(client=fake)

    metrics = FundamentalsMetrics(ticker="NVDA", pe_ratio=45.2, gross_margin=0.73)
    key = make_cache_key("fundamentals", "NVDA")

    assert await cache.get(key, FundamentalsMetrics) is None
    assert await cache.set(key, metrics, ttl_seconds=21_600) is True
    assert fake.ttls[key] == 21_600
    assert await cache.get(key, FundamentalsMetrics) == metrics

    articles = [
        NewsArticle(
            ticker="NVDA",
            headline="Strong Data Center Demand",
            source="Reuters",
            url="https://example.com/1",
            published_at=datetime(2026, 12, 20, tzinfo=UTC),
        )
    ]
    news_key = make_cache_key("news", "NVDA")
    assert await cache.set(news_key, articles, ttl_seconds=3_600, value_type=list[NewsArticle]) is True
    assert await cache.get(news_key, list[NewsArticle]) == articles

    assert await cache.delete(key) is True
    assert await cache.get(key, FundamentalsMetrics) is None
    assert await cache.ping() is True


async def test_redis_cache_fails_open_when_redis_is_unavailable() -> None:
    cache = RedisCache(client=BrokenAsyncRedis())
    metrics = FundamentalsMetrics(ticker="NVDA", pe_ratio=45.2)

    assert await cache.get("cc:fundamentals:NVDA", FundamentalsMetrics) is None
    assert await cache.set("cc:fundamentals:NVDA", metrics, ttl_seconds=60) is False
    assert await cache.delete("cc:fundamentals:NVDA") is False
    assert await cache.ping() is False


async def test_redis_cache_ignores_corrupt_json_payload() -> None:
    fake = FakeAsyncRedis()
    fake.store["cc:fundamentals:NVDA"] = "{not valid json"
    cache = RedisCache(client=fake)

    assert await cache.get("cc:fundamentals:NVDA", FundamentalsMetrics) is None


def test_snapshot_store_save_load_and_missing_error(tmp_path: Path) -> None:
    store = SnapshotStore(base_dir=tmp_path)
    metrics = FundamentalsMetrics(ticker="NVDA", pe_ratio=45.2)

    saved_path = store.save("fundamentals", "NVDA", metrics)
    assert saved_path == tmp_path / "fundamentals" / "NVDA.json"
    assert store.exists("fundamentals", "NVDA")
    assert store.load("fundamentals", "NVDA", FundamentalsMetrics) == metrics

    # Keys with spaces/special chars get sanitized + hashed safely to avoid collisions.
    q1_path = store.path_for("web", "NVDA:China export risk?")
    q2_path = store.path_for("web", "NVDA:China export risk!")
    assert q1_path != q2_path
    assert q1_path.suffix == ".json"

    with pytest.raises(SnapshotNotFoundError, match="DATA_MODE=record"):
        store.load("fundamentals", "AMD", FundamentalsMetrics)


async def test_get_or_fetch_live_mode_uses_cache_and_falls_back_when_down() -> None:
    fake = FakeAsyncRedis()
    cache = RedisCache(client=fake)
    calls = 0

    async def fetch_metrics() -> FundamentalsMetrics:
        nonlocal calls
        calls += 1
        return FundamentalsMetrics(ticker="NVDA", pe_ratio=45.2)

    first = await get_or_fetch(
        namespace="fundamentals",
        key="NVDA",
        value_type=FundamentalsMetrics,
        fetcher=fetch_metrics,
        ttl_seconds=21_600,
        mode="live",
        cache=cache,
    )
    second = await get_or_fetch(
        namespace="fundamentals",
        key="NVDA",
        value_type=FundamentalsMetrics,
        fetcher=fetch_metrics,
        ttl_seconds=21_600,
        mode="live",
        cache=cache,
    )
    assert first == second
    assert calls == 1

    # When Redis is down, live mode seamlessly falls back to calling the fetcher.
    broken_cache = RedisCache(client=BrokenAsyncRedis())
    third = await get_or_fetch(
        namespace="fundamentals",
        key="NVDA",
        value_type=FundamentalsMetrics,
        fetcher=fetch_metrics,
        ttl_seconds=21_600,
        mode="live",
        cache=broken_cache,
    )
    assert third == first
    assert calls == 2


async def test_get_or_fetch_record_and_replay_modes(tmp_path: Path) -> None:
    store = SnapshotStore(base_dir=tmp_path)
    calls = 0

    async def fetch_peers() -> list[str]:
        nonlocal calls
        calls += 1
        return ["AMD", "INTC", "AVGO"]

    recorded = await get_or_fetch(
        namespace="peers",
        key="NVDA",
        value_type=list[str],
        fetcher=fetch_peers,
        ttl_seconds=21_600,
        mode="record",
        snapshot_store=store,
    )
    assert recorded == ["AMD", "INTC", "AVGO"]
    assert calls == 1
    assert store.exists("peers", "NVDA")

    # Replay must not invoke the live fetcher at all.
    async def should_not_be_called() -> list[str]:
        raise AssertionError("Replay mode must not call live fetcher")

    replayed = await get_or_fetch(
        namespace="peers",
        key="NVDA",
        value_type=list[str],
        fetcher=should_not_be_called,
        ttl_seconds=21_600,
        mode="replay",
        snapshot_store=store,
    )
    assert replayed == ["AMD", "INTC", "AVGO"]

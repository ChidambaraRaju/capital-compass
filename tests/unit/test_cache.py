"""Unit tests for the fail-open async Redis TTL cache."""

from datetime import UTC, datetime

from redis.exceptions import ConnectionError as RedisConnectionError

from capital_compass.data import RedisCache, make_cache_key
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


async def test_redis_cache_get_or_set_and_fail_open() -> None:
    fake = FakeAsyncRedis()
    cache = RedisCache(client=fake)
    calls = 0

    async def fetch_metrics() -> FundamentalsMetrics:
        nonlocal calls
        calls += 1
        return FundamentalsMetrics(ticker="NVDA", pe_ratio=45.2)

    first = await cache.get_or_set("cc:fundamentals:NVDA", FundamentalsMetrics, 21_600, fetch_metrics)
    second = await cache.get_or_set("cc:fundamentals:NVDA", FundamentalsMetrics, 21_600, fetch_metrics)
    assert first == second
    assert calls == 1

    # Corrupt JSON is ignored cleanly.
    fake.store["cc:fundamentals:NVDA"] = "{not valid json"
    assert await cache.get("cc:fundamentals:NVDA", FundamentalsMetrics) is None

    # Unreachable Redis fails open and still calls fetcher.
    broken = RedisCache(client=BrokenAsyncRedis())
    third = await broken.get_or_set("cc:fundamentals:NVDA", FundamentalsMetrics, 60, fetch_metrics)
    assert third == first
    assert calls == 2
    assert await broken.delete("cc:fundamentals:NVDA") is False
    assert await broken.ping() is False

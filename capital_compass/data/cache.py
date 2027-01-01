"""Fail-open async Redis TTL cache for typed Pydantic models."""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from capital_compass.config import get_settings

logger = logging.getLogger(__name__)


def make_cache_key(namespace: str, *parts: str) -> str:
    """Build a readable Redis key (e.g. 'cc:fundamentals:NVDA')."""
    tokens = ["cc", "_".join(namespace.lower().split())]
    tokens.extend("_".join(part.split()) for part in parts if part.strip())
    return ":".join(tokens)


class RedisCache:
    """Thin async Redis cache that fails open (returns None / False) if Redis is down."""

    def __init__(self, redis_url: str | None = None, client: Any | None = None) -> None:
        self._owns_client = client is None
        if client is not None:
            self.client = client
        else:
            url = redis_url or get_settings().redis_url
            self.client = Redis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
            )

    async def get(self, key: str, value_type: Any) -> Any | None:
        """Fetch a cached value and parse it as `value_type`, or return None on miss/error."""
        try:
            raw = await self.client.get(key)
            if raw is None:
                return None
            # TypeAdapter handles both single Pydantic models and containers like list[NewsArticle].
            return TypeAdapter(value_type).validate_json(raw)
        except (RedisError, OSError, ValidationError) as exc:
            logger.warning("Redis GET failed for '%s': %s", key, exc)
            return None

    async def set(
        self,
        key: str,
        value: Any,
        ttl_seconds: int,
        value_type: Any | None = None,
    ) -> bool:
        """Serialize `value` to JSON and store it with a TTL. Returns False if Redis is down."""
        payload = TypeAdapter(value_type or Any).dump_json(value).decode("utf-8")
        try:
            await self.client.set(key, payload, ex=ttl_seconds)
            return True
        except (RedisError, OSError) as exc:
            logger.warning("Redis SET failed for '%s': %s", key, exc)
            return False

    async def delete(self, key: str) -> bool:
        """Delete a cached key, returning False if Redis is unreachable."""
        try:
            await self.client.delete(key)
            return True
        except (RedisError, OSError) as exc:
            logger.warning("Redis DELETE failed for '%s': %s", key, exc)
            return False

    async def ping(self) -> bool:
        """Return True if Redis responds to PING, False otherwise."""
        try:
            return bool(await self.client.ping())
        except (RedisError, OSError) as exc:
            logger.warning("Redis PING failed: %s", exc)
            return False

    async def get_or_set(
        self,
        key: str,
        value_type: Any,
        ttl_seconds: int,
        fetcher: Callable[[], Awaitable[Any]],
    ) -> Any:
        """Return cached value if present; otherwise call `fetcher()` and cache the result."""
        cached = await self.get(key, value_type)
        if cached is not None:
            return cached
        value = await fetcher()
        await self.set(key, value, ttl_seconds=ttl_seconds, value_type=value_type)
        return value

    async def aclose(self) -> None:
        """Close the underlying Redis connection pool if owned by this cache."""
        if self._owns_client and hasattr(self.client, "aclose"):
            await self.client.aclose()

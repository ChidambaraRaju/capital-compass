"""Fail-open async Redis TTL cache for typed Pydantic models."""

import logging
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
            # Why TypeAdapter instead of BaseModel.model_validate_json():
            # Some callers cache a single Pydantic model (e.g. FundamentalsData), while
            # others cache containers (e.g. list[NewsArticle], list[str]) which don't have
            # `.model_validate_json()`. TypeAdapter handles both uniformly and restores
            # nested models and types like `datetime` from JSON.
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
        # Serialize outside `try` so programming bugs (unserializable objects) fail loudly,
        # while Redis outages fail open. TypeAdapter handles both BaseModels and list[...] containers.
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

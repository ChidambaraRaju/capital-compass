"""Fail-open async Redis TTL cache for typed Pydantic models."""

import logging
import re
from typing import Any

from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from capital_compass.config import get_settings

logger = logging.getLogger(__name__)

_KEY_SAFE_RE = re.compile(r"[^A-Za-z0-9._:-]+")


def make_cache_key(namespace: str, *parts: str) -> str:
    """Build a deterministic, readable Redis key (e.g., ``cc:fundamentals:NVDA``)."""
    cleaned_ns = _KEY_SAFE_RE.sub("_", namespace.strip().lower()).strip("_")
    cleaned_parts = [
        _KEY_SAFE_RE.sub("_", part.strip()).strip("_")
        for part in parts
        if part.strip()
    ]
    return ":".join(["cc", cleaned_ns, *cleaned_parts])


class RedisCache:
    """Thin async Redis cache that serializes/deserializes Pydantic models.

    Designed to **fail open**: if Redis is unavailable, times out, or contains
    corrupt JSON, errors are logged and treated as a cache miss so callers fall
    through to a live fetch rather than crashing the research pipeline.
    """

    def __init__(
        self,
        redis_url: str | None = None,
        client: Any | None = None,
        socket_timeout: float = 2.0,
    ) -> None:
        self._redis_url = redis_url or get_settings().redis_url
        self._socket_timeout = socket_timeout
        self._client: Any | None = client
        self._owns_client = client is None

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = Redis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=self._socket_timeout,
                socket_timeout=self._socket_timeout,
            )
        return self._client

    async def get(self, key: str, value_type: Any) -> Any | None:
        """Fetch and validate a cached value, returning ``None`` on miss or error."""
        try:
            raw = await self._get_client().get(key)
        except (RedisError, OSError) as exc:
            logger.warning(
                "Redis GET failed for key '%s'; falling back to live fetch: %s",
                key,
                exc,
            )
            return None

        if raw is None:
            return None

        try:
            # TypeAdapter works like model_validate_json(), but also supports
            # non-BaseModel types such as list[NewsArticle] or list[str].
            # `value_type` tells Pydantic which target type to parse the JSON into.
            return TypeAdapter(value_type).validate_json(raw)
        except ValidationError as exc:
            logger.warning(
                "Cached payload for key '%s' failed validation; ignoring entry: %s",
                key,
                exc,
            )
            return None

    async def set(
        self,
        key: str,
        value: Any,
        ttl_seconds: int,
        value_type: Any | None = None,
    ) -> bool:
        """Serialize a value to JSON and store it in Redis with a TTL.

        Returns ``True`` on success, or ``False`` if Redis is unavailable.
        """
        # Pass `value_type` explicitly for containers like list[NewsArticle],
        # since type(value) is only plain `list`. For single BaseModel instances,
        # type(value) is already specific enough so `value_type` can be omitted.
        adapter = TypeAdapter(value_type if value_type is not None else type(value))
        payload = adapter.dump_json(value).decode("utf-8")

        try:
            await self._get_client().set(key, payload, ex=ttl_seconds)
            return True
        except (RedisError, OSError) as exc:
            logger.warning(
                "Redis SET failed for key '%s'; continuing without cache: %s",
                key,
                exc,
            )
            return False

    async def delete(self, key: str) -> bool:
        """Delete a cached key, failing open if Redis is unavailable."""
        try:
            await self._get_client().delete(key)
            return True
        except (RedisError, OSError) as exc:
            logger.warning("Redis DELETE failed for key '%s': %s", key, exc)
            return False

    async def ping(self) -> bool:
        """Return ``True`` if Redis responds to PING, ``False`` otherwise."""
        try:
            return bool(await self._get_client().ping())
        except (RedisError, OSError) as exc:
            logger.warning("Redis PING failed: %s", exc)
            return False

    async def close(self) -> None:
        """Close the underlying Redis connection pool if owned by this wrapper."""
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

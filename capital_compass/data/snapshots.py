"""Frozen market snapshot record/replay for offline tests and DeepEval benchmarks."""

import hashlib
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

from pydantic import TypeAdapter

from capital_compass.config import DataMode, get_settings
from capital_compass.data.cache import RedisCache, make_cache_key

T = TypeVar("T")

_FILENAME_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MAX_STEM_LENGTH = 80


class SnapshotNotFoundError(FileNotFoundError):
    """Raised in ``replay`` mode when no recorded snapshot exists for a key."""


def _sanitize_key(key: str) -> str:
    """Convert a cache/snapshot key into a safe, collision-resistant filename stem."""
    stripped = key.strip()
    cleaned = _FILENAME_SAFE_RE.sub("_", stripped).strip("_")
    # Preserve simple keys like "NVDA" verbatim; add a short hash if altered or long.
    if cleaned and cleaned == stripped and len(cleaned) <= _MAX_STEM_LENGTH:
        return cleaned
    digest = hashlib.sha256(stripped.encode("utf-8")).hexdigest()[:10]
    prefix = cleaned[:40] if cleaned else "item"
    return f"{prefix}_{digest}"


class SnapshotStore:
    """Stores and loads typed Pydantic payloads as readable JSON files on disk."""

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self.base_dir = Path(base_dir) if base_dir is not None else Path(get_settings().snapshot_dir)

    def path_for(self, namespace: str, key: str) -> Path:
        """Return the deterministic JSON file path for a namespace + key."""
        safe_ns = _sanitize_key(namespace.lower())
        safe_key = _sanitize_key(key)
        return self.base_dir / safe_ns / f"{safe_key}.json"

    def exists(self, namespace: str, key: str) -> bool:
        """Return ``True`` if a snapshot file exists for the given namespace and key."""
        return self.path_for(namespace, key).is_file()

    def save(
        self,
        namespace: str,
        key: str,
        value: Any,
        value_type: Any | None = None,
    ) -> Path:
        """Serialize a typed payload to pretty-printed JSON on disk."""
        path = self.path_for(namespace, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        adapter = TypeAdapter(value_type if value_type is not None else type(value))
        payload = adapter.dump_json(value, indent=2).decode("utf-8")
        path.write_text(payload, encoding="utf-8")
        return path

    def load(self, namespace: str, key: str, value_type: Any) -> Any:
        """Load and validate a typed payload from disk."""
        path = self.path_for(namespace, key)
        if not path.is_file():
            raise SnapshotNotFoundError(
                f"No recorded snapshot found at '{path}'. "
                "Run in DATA_MODE=record first to capture this snapshot."
            )
        raw = path.read_text(encoding="utf-8")
        return TypeAdapter(value_type).validate_json(raw)


async def get_or_fetch(
    *,
    namespace: str,
    key: str,
    value_type: Any,
    fetcher: Callable[[], Awaitable[T]],
    ttl_seconds: int,
    mode: DataMode | None = None,
    cache: RedisCache | None = None,
    snapshot_store: SnapshotStore | None = None,
) -> T:
    """Unified LIVE / RECORD / REPLAY data retrieval helper.

    - ``replay``: Load deterministically from disk (never hits Redis or live APIs).
    - ``record``: Call the live ``fetcher`` and write the payload to a JSON snapshot.
    - ``live``: Check Redis first; on miss (or if Redis is down), call ``fetcher``
      and best-effort store the result in Redis with ``ttl_seconds``.
    """
    active_mode = mode or get_settings().data_mode

    if active_mode == "replay":
        store = snapshot_store or SnapshotStore()
        return store.load(namespace, key, value_type)

    if active_mode == "record":
        value = await fetcher()
        store = snapshot_store or SnapshotStore()
        store.save(namespace, key, value, value_type=value_type)
        return value

    # Default: LIVE mode with fail-open Redis TTL caching.
    cache_key = make_cache_key(namespace, key)
    if cache is not None:
        cached = await cache.get(cache_key, value_type)
        if cached is not None:
            return cached

    value = await fetcher()

    if cache is not None:
        await cache.set(cache_key, value, ttl_seconds=ttl_seconds, value_type=value_type)

    return value

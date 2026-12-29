"""Frozen JSON snapshot record/replay and unified LIVE / RECORD / REPLAY helper."""

import hashlib
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from capital_compass.config import DataMode, get_settings
from capital_compass.data.cache import RedisCache, make_cache_key


class SnapshotNotFoundError(FileNotFoundError):
    """Raised in replay mode when no recorded snapshot exists for a key."""


def _to_safe_filename(text: str) -> str:
    """Convert a key or namespace into a safe file/folder name (without extension)."""
    text = text.strip()
    # Replace characters not allowed in file paths (like ':', '?', spaces) with '_'.
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")
    # If nothing changed and it's short (e.g. "NVDA"), keep the clean, readable name as-is.
    if cleaned and cleaned == text and len(cleaned) <= 80:
        return cleaned
    # Otherwise, append a short SHA-256 hash of the original text so two different keys
    # (e.g. "NVDA:risk?" and "NVDA:risk!") never map to the same filename.
    digest = hashlib.sha256(text.encode()).hexdigest()[:10]
    return f"{cleaned[:40] or 'item'}_{digest}"


class SnapshotStore:
    """Reads and writes typed Pydantic payloads as pretty-printed JSON files."""

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self.base_dir = Path(base_dir or get_settings().snapshot_dir)

    def path_for(self, namespace: str, key: str) -> Path:
        return self.base_dir / _to_safe_filename(namespace.lower()) / f"{_to_safe_filename(key)}.json"

    def exists(self, namespace: str, key: str) -> bool:
        return self.path_for(namespace, key).is_file()

    def save(
        self,
        namespace: str,
        key: str,
        value: Any,
        value_type: Any | None = None,
    ) -> Path:
        path = self.path_for(namespace, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        adapter = TypeAdapter(value_type or type(value))
        path.write_bytes(adapter.dump_json(value, indent=2))
        return path

    def load(self, namespace: str, key: str, value_type: Any) -> Any:
        path = self.path_for(namespace, key)
        if not path.is_file():
            raise SnapshotNotFoundError(
                f"No recorded snapshot at '{path}'. Run with DATA_MODE=record first."
            )
        return TypeAdapter(value_type).validate_json(path.read_bytes())


async def get_or_fetch(
    *,
    namespace: str,
    key: str,
    value_type: Any,
    fetcher: Callable[[], Awaitable[Any]],
    ttl_seconds: int,
    mode: DataMode | None = None,
    cache: RedisCache | None = None,
    snapshot_store: SnapshotStore | None = None,
) -> Any:
    """Fetch data by mode: replay (disk), record (API -> disk), or live (Redis -> API)."""
    active_mode = mode or get_settings().data_mode

    if active_mode == "replay":
        return (snapshot_store or SnapshotStore()).load(namespace, key, value_type)

    if active_mode == "record":
        value = await fetcher()
        (snapshot_store or SnapshotStore()).save(namespace, key, value, value_type=value_type)
        return value

    # LIVE mode: bypass cache logic when no RedisCache is configured.
    if cache is None:
        return await fetcher()

    cache_key = make_cache_key(namespace, key)
    cached = await cache.get(cache_key, value_type)
    if cached is not None:
        return cached

    value = await fetcher()
    await cache.set(cache_key, value, ttl_seconds=ttl_seconds, value_type=value_type)
    return value

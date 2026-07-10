"""Fetch and cache the Mullvad relay list."""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

from .config import Config, cache_dir
from .models import Relay


class RelayFetchError(RuntimeError):
    pass


def relay_cache_path() -> Path:
    return cache_dir() / "relays.json"


def _read_cache(path: Path) -> list[dict] | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def get_relays(cfg: Config, refresh: bool = False) -> tuple[list[Relay], str]:
    """Return (relays, source) where source is 'cache', 'api', or 'stale-cache'."""
    cache = relay_cache_path()
    ttl = cfg.relays.cache_ttl_minutes * 60

    if not refresh and cache.exists() and (time.time() - cache.stat().st_mtime) < ttl:
        data = _read_cache(cache)
        if data:
            return [Relay.from_api(d) for d in data], "cache"

    try:
        resp = httpx.get(cfg.relays.url, timeout=15, follow_redirects=True)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, list) or not data:
            raise RelayFetchError(f"unexpected relay API response from {cfg.relays.url}")
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data))
        return [Relay.from_api(d) for d in data], "api"
    except (httpx.HTTPError, OSError) as exc:
        stale = _read_cache(cache) if cache.exists() else None
        if stale:
            return [Relay.from_api(d) for d in stale], "stale-cache"
        raise RelayFetchError(f"could not fetch relay list: {exc}") from exc

"""Download throughput measurement over the active tunnel."""

from __future__ import annotations

import time

import httpx

from .models import BandwidthResult, Relay

_CHUNK = 1 << 16


async def measure_download(relay: Relay, url: str, duration_s: float) -> BandwidthResult:
    """Stream from `url` for up to `duration_s` seconds and compute Mbps."""
    total = 0
    started = None
    try:
        timeout = httpx.Timeout(connect=10, read=15, write=15, pool=10)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            async with client.stream("GET", url) as resp:
                resp.raise_for_status()
                started = time.perf_counter()
                async for chunk in resp.aiter_bytes(_CHUNK):
                    total += len(chunk)
                    if time.perf_counter() - started >= duration_s:
                        break
    except httpx.HTTPError as exc:
        return BandwidthResult(hostname=relay.hostname, error=f"{type(exc).__name__}: {exc}")
    if started is None or total == 0:
        return BandwidthResult(hostname=relay.hostname, error="no data received")
    elapsed = time.perf_counter() - started
    return BandwidthResult(
        hostname=relay.hostname,
        mbps=total * 8 / elapsed / 1_000_000,
        seconds=elapsed,
        bytes=total,
    )

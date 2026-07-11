"""Download throughput measurement over the active tunnel."""

from __future__ import annotations

import time
from typing import Callable

import httpx

from .models import BandwidthResult, Relay

_CHUNK = 1 << 16

# Called with (mbps_so_far, elapsed_seconds) as the download progresses.
ProgressFn = Callable[[float, float], None]
# Called with (mbps_so_far, elapsed_seconds); return True to stop the test early.
ShouldStopFn = Callable[[float, float], bool]


async def measure_download(
    relay: Relay,
    url: str,
    duration_s: float,
    on_progress: ProgressFn | None = None,
    should_stop: ShouldStopFn | None = None,
) -> BandwidthResult:
    """Stream from `url` for up to `duration_s` seconds and compute Mbps.

    The URL is fetched repeatedly (reusing the connection) until the duration
    window is filled, so the test isn't cut short by the file size.

    If *should_stop* is provided, it is called on every chunk with the current
    Mbps and elapsed seconds. If it returns True, the test stops early and the
    result is marked ``fast_failed=True``.
    """
    total = 0
    started = None
    fast_failed = False
    try:
        timeout = httpx.Timeout(connect=10, read=15, write=15, pool=10)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            while True:
                request_bytes = 0
                async with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    if started is None:
                        started = time.perf_counter()
                    async for chunk in resp.aiter_bytes(_CHUNK):
                        request_bytes += len(chunk)
                        total += len(chunk)
                        elapsed = time.perf_counter() - started
                        mbps = total * 8 / elapsed / 1_000_000 if elapsed > 0 else 0.0
                        if on_progress:
                            on_progress(mbps, elapsed)
                        if should_stop and should_stop(mbps, elapsed):
                            fast_failed = True
                            break
                        if elapsed >= duration_s:
                            break
                if fast_failed:
                    break
                if time.perf_counter() - started >= duration_s or request_bytes == 0:
                    break
    except httpx.HTTPStatusError as exc:
        return BandwidthResult(
            hostname=relay.hostname,
            error=f"HTTP {exc.response.status_code} from test URL",
        )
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
        fast_failed=fast_failed,
    )

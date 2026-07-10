"""Concurrent ICMP probing.

Two backends:

- ``icmp``: in-process unprivileged ICMP datagram sockets via icmplib. Fastest
  and cheapest (no process per probe, sub-second intervals), but requires the
  OS to allow unprivileged ICMP (macOS: always; Linux: ``net.ipv4.ping_group_range``).
- ``system``: falls back to the platform ``ping`` binary, one short-lived
  process per relay, still fully concurrent.

``detect_backend("auto")`` picks icmp when the socket can actually be opened.
"""

from __future__ import annotations

import asyncio
import math
import re
import shutil
import sys
from collections.abc import Callable

from .models import ProbeResult, Relay

_LOSS_RE = re.compile(r"([\d.]+)% packet loss")
_RTT_RE = re.compile(r"=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms")


def detect_backend(preference: str = "auto") -> str:
    if preference in ("icmp", "system"):
        return preference
    try:
        from icmplib.sockets import ICMPv4Socket

        sock = ICMPv4Socket(privileged=False)
        sock.close()
        return "icmp"
    except Exception:
        if shutil.which("ping") is None:
            raise RuntimeError(
                "no usable ping backend: unprivileged ICMP sockets are not "
                "permitted and no 'ping' binary was found"
            )
        return "system"


def _dead(relay: Relay, count: int, error: str | None = None) -> ProbeResult:
    return ProbeResult(
        hostname=relay.hostname,
        address=relay.ipv4_addr_in,
        sent=count,
        received=0,
        loss_pct=100.0,
        error=error,
    )


async def _ping_icmp(relay: Relay, count: int, timeout_ms: int, interval_ms: int) -> ProbeResult:
    from icmplib import async_ping

    try:
        host = await async_ping(
            relay.ipv4_addr_in,
            count=count,
            interval=interval_ms / 1000,
            timeout=timeout_ms / 1000,
            privileged=False,
        )
    except Exception as exc:
        return _dead(relay, count, error=str(exc))
    return ProbeResult(
        hostname=relay.hostname,
        address=relay.ipv4_addr_in,
        sent=host.packets_sent,
        received=host.packets_received,
        loss_pct=host.packet_loss * 100,
        rtt_min=host.min_rtt,
        rtt_avg=host.avg_rtt,
        rtt_max=host.max_rtt,
        jitter=host.jitter,
    )


def _system_ping_args(address: str, count: int, timeout_ms: int, interval_ms: int) -> tuple[list[str], float]:
    # Sub-0.1s intervals need root on macOS; sub-0.2s on Linux.
    interval = max(interval_ms / 1000, 0.2)
    deadline = math.ceil(count * (interval + timeout_ms / 1000) + 1)
    if sys.platform == "darwin":
        args = [
            "ping", "-n", "-q",
            "-c", str(count),
            "-i", f"{interval:.1f}",
            "-W", str(int(timeout_ms)),
            "-t", str(deadline),
            address,
        ]
    else:
        args = [
            "ping", "-n", "-q",
            "-c", str(count),
            "-i", f"{interval:.1f}",
            "-W", f"{timeout_ms / 1000:.1f}",
            "-w", str(deadline),
            address,
        ]
    return args, float(deadline)


def parse_ping_output(relay: Relay, count: int, text: str) -> ProbeResult:
    """Parse `ping -q` summary output (macOS and Linux formats)."""
    loss_m = _LOSS_RE.search(text)
    rtt_m = _RTT_RE.search(text)
    if rtt_m is None:
        return _dead(relay, count, error="unreachable")
    loss = float(loss_m.group(1)) if loss_m else 0.0
    rtt_min, rtt_avg, rtt_max, jitter = (float(rtt_m.group(i)) for i in range(1, 5))
    return ProbeResult(
        hostname=relay.hostname,
        address=relay.ipv4_addr_in,
        sent=count,
        received=max(round(count * (1 - loss / 100)), 1),
        loss_pct=loss,
        rtt_min=rtt_min,
        rtt_avg=rtt_avg,
        rtt_max=rtt_max,
        jitter=jitter,
    )


async def _ping_system(relay: Relay, count: int, timeout_ms: int, interval_ms: int) -> ProbeResult:
    args, deadline = _system_ping_args(relay.ipv4_addr_in, count, timeout_ms, interval_ms)
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        return _dead(relay, count, error=str(exc))
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=deadline + 3)
    except (TimeoutError, asyncio.TimeoutError):
        proc.kill()
        return _dead(relay, count, error="timeout")
    return parse_ping_output(relay, count, stdout.decode(errors="replace"))


async def probe_relays(
    relays: list[Relay],
    *,
    count: int,
    timeout_ms: int,
    interval_ms: int,
    concurrency: int,
    backend: str,
    on_result: Callable[[ProbeResult], None] | None = None,
) -> list[ProbeResult]:
    """Probe all relays concurrently; results are in input order."""
    sem = asyncio.Semaphore(max(concurrency, 1))
    ping = _ping_icmp if backend == "icmp" else _ping_system

    async def one(relay: Relay) -> ProbeResult:
        async with sem:
            result = await ping(relay, count, timeout_ms, interval_ms)
        if on_result is not None:
            on_result(result)
        return result

    return list(await asyncio.gather(*(one(r) for r in relays)))

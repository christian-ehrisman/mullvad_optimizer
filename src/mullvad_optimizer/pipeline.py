"""Tiered testing pipeline.

Stage 1 — cheap concurrent ICMP sweep across every relay that passed filters.
Stage 2 — longer probe of the stage-1 leaders for stable jitter/loss numbers.
Stage 3 — (optional) connect through each finalist via the Mullvad daemon and
measure real download throughput, then restore the previous VPN state unless
the best relay is being applied.
"""

from __future__ import annotations

import asyncio
import time
from typing import Protocol

from . import mullvad_cli
from .bandwidth import measure_download
from .config import BandwidthConfig, Config, ScoreConfig
from .models import BandwidthResult, PipelineReport, ProbeResult, Relay, RelayResult
from .probe import detect_backend, probe_relays


class Hooks(Protocol):
    def stage_start(self, stage: str, total: int, description: str) -> None: ...
    def advance(self, stage: str) -> None: ...
    def stage_done(self, stage: str, note: str | None = None) -> None: ...
    def note(self, message: str) -> None: ...
    def bandwidth_start(self, hostname: str, duration_s: float) -> None: ...
    def bandwidth_tick(self, hostname: str, mbps: float, seconds: float) -> None: ...


class NullHooks:
    def stage_start(self, stage: str, total: int, description: str) -> None:
        pass

    def advance(self, stage: str) -> None:
        pass

    def stage_done(self, stage: str, note: str | None = None) -> None:
        pass

    def note(self, message: str) -> None:
        pass

    def bandwidth_start(self, hostname: str, duration_s: float) -> None:
        pass

    def bandwidth_tick(self, hostname: str, mbps: float, seconds: float) -> None:
        pass


class FastFailTracker:
    """Track the best sustained throughput and decide when to stop slow relays.

    After the first relay completes a full (non-fast-failed) bandwidth test,
    its throughput becomes the benchmark. For subsequent relays, if throughput
    stays below ``ratio * benchmark`` for ``sustained_s`` seconds (after
    ``min_observations_s`` of warm-up), the test is stopped early.
    """

    def __init__(self, cfg: BandwidthConfig) -> None:
        self._ratio = cfg.fast_fail_ratio
        self._min_observations_s = cfg.fast_fail_min_observations_s
        self._sustained_s = cfg.fast_fail_sustained_s
        self._benchmark: float | None = None
        self._below_since: float | None = None

    def record_completed(self, result: BandwidthResult) -> None:
        """Set the benchmark from a completed (non-fast-failed) test."""
        if result.error is None and not result.fast_failed and result.mbps > 0:
            self._benchmark = result.mbps

    def should_stop(self, mbps: float, elapsed: float) -> bool:
        """Return True if the current relay should be stopped early."""
        if self._benchmark is None or self._benchmark <= 0:
            return False
        if elapsed < self._min_observations_s:
            return False
        threshold = self._ratio * self._benchmark
        if mbps >= threshold:
            self._below_since = None
            return False
        # Throughput is below threshold — track how long it's been sustained
        if self._below_since is None:
            self._below_since = elapsed
        return (elapsed - self._below_since) >= self._sustained_s

    @property
    def benchmark(self) -> float | None:
        return self._benchmark


def effective_ms(probe: ProbeResult, score: ScoreConfig) -> float:
    """Latency adjusted for jitter and loss, in milliseconds (lower is better)."""
    return (
        probe.rtt_avg
        + score.jitter_weight * probe.jitter
        + score.loss_weight_ms * probe.loss_pct
    )


def assign_combined_scores(candidates: list[RelayResult], score: ScoreConfig) -> list[RelayResult]:
    """Set normalized latency+bandwidth scores; returns scored results, best first."""
    scored = [
        rr
        for rr in candidates
        if rr.bandwidth is not None
        and rr.bandwidth.error is None
        and rr.effective_ms is not None
    ]
    if not scored:
        return []
    effs = [rr.effective_ms for rr in scored]
    bws = [rr.bandwidth.mbps for rr in scored]
    eff_lo, eff_hi = min(effs), max(effs)
    bw_lo, bw_hi = min(bws), max(bws)
    for rr in scored:
        lat_n = (rr.effective_ms - eff_lo) / (eff_hi - eff_lo) if eff_hi > eff_lo else 0.0
        bw_n = (rr.bandwidth.mbps - bw_lo) / (bw_hi - bw_lo) if bw_hi > bw_lo else 0.0
        rr.score = score.latency_weight * lat_n - score.bandwidth_weight * bw_n
    scored.sort(key=lambda rr: rr.score)
    return scored


async def _bandwidth_stage(
    cfg: Config,
    candidates: list[RelayResult],
    report: PipelineReport,
    hooks: Hooks,
) -> None:
    tracker = FastFailTracker(cfg.bandwidth) if cfg.bandwidth.fast_fail else None
    for rr in candidates:
        relay = rr.relay
        hooks.bandwidth_start(relay.hostname, cfg.bandwidth.duration_s)
        try:
            mullvad_cli.set_location(relay.hostname)
            if mullvad_cli.is_connected():
                mullvad_cli.reconnect(wait=True, timeout=cfg.bandwidth.connect_timeout_s)
            else:
                mullvad_cli.connect(wait=True, timeout=cfg.bandwidth.connect_timeout_s)
            await asyncio.sleep(cfg.bandwidth.settle_s)
            actual = mullvad_cli.connected_hostname()
            if actual and actual != relay.hostname:
                note = f"expected tunnel via {relay.hostname} but connected to {actual}"
                report.notes.append(note)
                hooks.note(note)
            rr.bandwidth = await measure_download(
                relay,
                cfg.bandwidth.url,
                cfg.bandwidth.duration_s,
                on_progress=lambda mbps, secs, h=relay.hostname: hooks.bandwidth_tick(h, mbps, secs),
                should_stop=tracker.should_stop if tracker else None,
            )
        except mullvad_cli.MullvadError as exc:
            rr.bandwidth = BandwidthResult(hostname=relay.hostname, error=str(exc))
        if rr.bandwidth.error is not None:
            note = f"{relay.hostname}: bandwidth test failed — {rr.bandwidth.error}"
            report.notes.append(note)
            hooks.note(note)
        elif rr.bandwidth.fast_failed:
            note = (
                f"{relay.hostname}: fast-failed at {rr.bandwidth.mbps:.0f} Mbps "
                f"after {rr.bandwidth.seconds:.1f}s "
                f"(benchmark {tracker.benchmark:.0f} Mbps)" if tracker else ""
            )
            if note:
                report.notes.append(note)
                hooks.note(note)
        if tracker:
            tracker.record_completed(rr.bandwidth)
        hooks.advance("bandwidth")
    report.bandwidth_tested = len(candidates)


async def run_pipeline(
    cfg: Config,
    relays: list[Relay],
    *,
    bandwidth: bool,
    bandwidth_top: int,
    refine_top: int,
    apply: bool,
    hooks: Hooks | None = None,
) -> PipelineReport:
    hooks = hooks or NullHooks()
    report = PipelineReport(matched=len(relays))
    report.backend = detect_backend(cfg.ping.backend)

    # Stage 1: sweep everything
    hooks.stage_start("ping", len(relays), f"[1/3] Ping sweep ({report.backend})")
    stage1 = await probe_relays(
        relays,
        count=cfg.ping.count,
        timeout_ms=cfg.ping.timeout_ms,
        interval_ms=cfg.ping.interval_ms,
        concurrency=cfg.ping.concurrency,
        backend=report.backend,
        on_result=lambda _r: hooks.advance("ping"),
    )
    results = [RelayResult(relay=r, ping=p) for r, p in zip(relays, stage1)]
    report.probed = len(results)
    for rr in results:
        if rr.ping is not None and rr.ping.alive:
            rr.effective_ms = effective_ms(rr.ping, cfg.score)
    alive = sorted(
        (rr for rr in results if rr.effective_ms is not None),
        key=lambda rr: rr.effective_ms,
    )
    report.reachable = len(alive)
    hooks.stage_done("ping", f"{len(alive)}/{len(results)} reachable")

    # Stage 2: refine the leaders
    leaders = alive[: max(refine_top, 1)]
    if leaders and cfg.refine.count > 0:
        hooks.stage_start("refine", len(leaders), f"[2/3] Refining top {len(leaders)}")
        refined = await probe_relays(
            [rr.relay for rr in leaders],
            count=cfg.refine.count,
            timeout_ms=cfg.refine.timeout_ms,
            interval_ms=cfg.refine.interval_ms,
            concurrency=cfg.refine.concurrency,
            backend=report.backend,
            on_result=lambda _r: hooks.advance("refine"),
        )
        for rr, probe in zip(leaders, refined):
            rr.refine = probe
            rr.effective_ms = effective_ms(probe, cfg.score) if probe.alive else None
        report.refined = len(leaders)
        alive = sorted(
            (rr for rr in results if rr.effective_ms is not None),
            key=lambda rr: rr.effective_ms,
        )
        leaders = [rr for rr in alive if rr.refine is not None]
        hooks.stage_done("refine")

    # Stage 3: bandwidth through the tunnel (optional)
    scored: list[RelayResult] = []
    saved: mullvad_cli.SavedState | None = None
    if bandwidth and leaders:
        candidates = leaders[: max(bandwidth_top, 1)]
        hooks.stage_start("bandwidth", len(candidates), f"[3/3] Bandwidth, top {len(candidates)}")
        saved = mullvad_cli.capture_state()
        try:
            await _bandwidth_stage(cfg, candidates, report, hooks)
        finally:
            if not apply and saved is not None:
                try:
                    warning = mullvad_cli.restore_state(saved, cfg.bandwidth.connect_timeout_s)
                    if warning:
                        report.notes.append(warning)
                        hooks.note(warning)
                except mullvad_cli.MullvadError as exc:
                    note = f"failed to restore previous VPN state: {exc}"
                    report.notes.append(note)
                    hooks.note(note)
        scored = assign_combined_scores(candidates, cfg.score)
        hooks.stage_done("bandwidth")

    # Final ordering: bandwidth-scored finalists first, then the rest by latency
    if scored:
        scored_set = {id(rr) for rr in scored}
        ordered = scored + [rr for rr in alive if id(rr) not in scored_set]
    else:
        for rr in alive:
            rr.score = rr.effective_ms
        ordered = alive
    for rank, rr in enumerate(ordered, start=1):
        rr.rank = rank
    dead = [rr for rr in results if rr.effective_ms is None]
    report.results = ordered + dead

    best = report.best
    if apply and best is not None:
        mullvad_cli.set_location(best.relay.hostname)
        if mullvad_cli.is_connected():
            mullvad_cli.reconnect(wait=True, timeout=cfg.bandwidth.connect_timeout_s)
        else:
            mullvad_cli.connect(wait=True, timeout=cfg.bandwidth.connect_timeout_s)
        report.applied = True
        note = f"applied and connected: {best.relay.hostname}"
        report.notes.append(note)
        hooks.note(note)

    return report

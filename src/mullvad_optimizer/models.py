"""Core data types shared across the pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class Relay:
    """A Mullvad relay as described by the public relay API."""

    hostname: str
    country_code: str
    country_name: str
    city_code: str
    city_name: str
    fqdn: str
    active: bool
    owned: bool
    provider: str
    ipv4_addr_in: str
    type: str
    network_port_speed: int = 0
    daita: bool = False
    ipv6_addr_in: str | None = None

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> "Relay":
        return cls(
            hostname=d["hostname"],
            country_code=d.get("country_code", ""),
            country_name=d.get("country_name", ""),
            city_code=d.get("city_code", ""),
            city_name=d.get("city_name", ""),
            fqdn=d.get("fqdn", ""),
            active=bool(d.get("active", False)),
            owned=bool(d.get("owned", False)),
            provider=d.get("provider", ""),
            ipv4_addr_in=d.get("ipv4_addr_in", ""),
            type=d.get("type", ""),
            network_port_speed=int(d.get("network_port_speed") or 0),
            daita=bool(d.get("daita", False)),
            ipv6_addr_in=d.get("ipv6_addr_in"),
        )

    @property
    def location(self) -> str:
        return f"{self.city_name}, {self.country_name}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "hostname": self.hostname,
            "country_code": self.country_code,
            "country_name": self.country_name,
            "city_code": self.city_code,
            "city_name": self.city_name,
            "provider": self.provider,
            "owned": self.owned,
            "active": self.active,
            "type": self.type,
            "ipv4_addr_in": self.ipv4_addr_in,
            "network_port_speed_gbps": self.network_port_speed,
            "daita": self.daita,
        }


@dataclass(slots=True)
class ProbeResult:
    """Outcome of one ICMP probe run against a relay."""

    hostname: str
    address: str
    sent: int
    received: int
    loss_pct: float  # 0..100
    rtt_min: float = 0.0  # ms
    rtt_avg: float = 0.0
    rtt_max: float = 0.0
    jitter: float = 0.0
    error: str | None = None

    @property
    def alive(self) -> bool:
        return self.received > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "sent": self.sent,
            "received": self.received,
            "loss_pct": round(self.loss_pct, 2),
            "rtt_min_ms": round(self.rtt_min, 3),
            "rtt_avg_ms": round(self.rtt_avg, 3),
            "rtt_max_ms": round(self.rtt_max, 3),
            "jitter_ms": round(self.jitter, 3),
            "error": self.error,
        }


@dataclass(slots=True)
class BandwidthResult:
    """Outcome of a download test run while connected through a relay."""

    hostname: str
    mbps: float = 0.0
    seconds: float = 0.0
    bytes: int = 0
    error: str | None = None
    fast_failed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "download_mbps": round(self.mbps, 2),
            "seconds": round(self.seconds, 2),
            "bytes": self.bytes,
            "error": self.error,
            "fast_failed": self.fast_failed,
        }


@dataclass
class RelayResult:
    """Aggregated per-relay results across all pipeline stages."""

    relay: Relay
    ping: ProbeResult | None = None
    refine: ProbeResult | None = None
    bandwidth: BandwidthResult | None = None
    effective_ms: float | None = None
    score: float | None = None
    rank: int | None = None

    @property
    def best_probe(self) -> ProbeResult | None:
        if self.refine is not None and self.refine.alive:
            return self.refine
        return self.ping

    @property
    def alive(self) -> bool:
        probe = self.best_probe
        return probe is not None and probe.alive

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.relay.to_dict(),
            "rank": self.rank,
            "effective_latency_ms": (
                round(self.effective_ms, 3) if self.effective_ms is not None else None
            ),
            "score": round(self.score, 4) if self.score is not None else None,
            "ping": self.ping.to_dict() if self.ping else None,
            "refine": self.refine.to_dict() if self.refine else None,
            "bandwidth": self.bandwidth.to_dict() if self.bandwidth else None,
        }


@dataclass
class PipelineReport:
    """Everything a pipeline run produced, in final ranked order."""

    results: list[RelayResult] = field(default_factory=list)
    matched: int = 0
    probed: int = 0
    reachable: int = 0
    refined: int = 0
    bandwidth_tested: int = 0
    backend: str = ""
    applied: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def best(self) -> RelayResult | None:
        for rr in self.results:
            if rr.alive:
                return rr
        return None

    def to_dict(self) -> dict[str, Any]:
        best = self.best
        return {
            "counts": {
                "matched": self.matched,
                "probed": self.probed,
                "reachable": self.reachable,
                "refined": self.refined,
                "bandwidth_tested": self.bandwidth_tested,
            },
            "ping_backend": self.backend,
            "applied": self.applied,
            "notes": self.notes,
            "best": best.to_dict() if best else None,
            "results": [rr.to_dict() for rr in self.results],
        }

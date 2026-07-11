"""Configuration schema, loading, and defaults.

Config lives in TOML at ``~/.config/mullvad-optimizer/config.toml`` (or
``$XDG_CONFIG_HOME``, or the path in ``$MULLVAD_OPTIMIZER_CONFIG``).
CLI flags always override config values.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from dataclasses import fields as dc_fields
from pathlib import Path

APP_NAME = "mullvad-optimizer"
CONFIG_ENV_VAR = "MULLVAD_OPTIMIZER_CONFIG"
RELAY_API_URL = "https://api.mullvad.net/www/relays/all/"
# Cloudflare rejects __down requests much above ~90 MB with HTTP 403; the
# downloader loops requests until duration_s is filled, so 50 MB is plenty.
DEFAULT_BANDWIDTH_URL = "https://speed.cloudflare.com/__down?bytes=50000000"


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return Path(base) / APP_NAME


def default_config_path() -> Path:
    return config_dir() / "config.toml"


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")
    return Path(base) / APP_NAME


@dataclass
class RelaysConfig:
    url: str = RELAY_API_URL
    cache_ttl_minutes: int = 60
    types: list[str] = field(default_factory=lambda: ["wireguard"])
    active_only: bool = True


@dataclass
class FiltersConfig:
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)
    providers: list[str] = field(default_factory=list)
    owned_only: bool = False
    min_port_speed: int = 0
    require_daita: bool = False


@dataclass
class PingConfig:
    backend: str = "auto"  # auto | icmp | system
    concurrency: int = 128
    count: int = 3
    interval_ms: int = 200
    timeout_ms: int = 1000


@dataclass
class RefineConfig:
    top: int = 20
    count: int = 10
    interval_ms: int = 150
    timeout_ms: int = 1500
    concurrency: int = 16


@dataclass
class BandwidthConfig:
    enabled: bool = False
    top: int = 5
    url: str = DEFAULT_BANDWIDTH_URL
    duration_s: float = 8.0
    connect_timeout_s: float = 45.0
    settle_s: float = 1.0
    fast_fail: bool = False
    fast_fail_ratio: float = 0.5
    fast_fail_min_observations_s: float = 2.0
    fast_fail_sustained_s: float = 2.0


@dataclass
class ScoreConfig:
    latency_weight: float = 1.0
    jitter_weight: float = 0.5
    loss_weight_ms: float = 5.0  # ms of penalty per percent of packet loss
    bandwidth_weight: float = 1.0


@dataclass
class Config:
    relays: RelaysConfig = field(default_factory=RelaysConfig)
    filters: FiltersConfig = field(default_factory=FiltersConfig)
    ping: PingConfig = field(default_factory=PingConfig)
    refine: RefineConfig = field(default_factory=RefineConfig)
    bandwidth: BandwidthConfig = field(default_factory=BandwidthConfig)
    score: ScoreConfig = field(default_factory=ScoreConfig)
    source: Path | None = None
    warnings: list[str] = field(default_factory=list)


_SECTIONS = ("relays", "filters", "ping", "refine", "bandwidth", "score")


def _apply_section(obj: object, data: dict, section: str, warnings: list[str]) -> None:
    valid = {f.name for f in dc_fields(obj)}  # type: ignore[arg-type]
    for key, value in data.items():
        if key in valid:
            setattr(obj, key, value)
        else:
            warnings.append(f"unknown config key [{section}].{key} ignored")


def load_config(path: Path | None = None) -> Config:
    """Load config, merging file values over built-in defaults.

    An explicitly requested path must exist; the default path is optional.
    """
    cfg = Config()
    explicit = path is not None
    if path is None:
        env = os.environ.get(CONFIG_ENV_VAR)
        path = Path(env) if env else default_config_path()

    if not path.exists():
        if explicit:
            raise FileNotFoundError(f"config file not found: {path}")
        return cfg

    with path.open("rb") as fh:
        data = tomllib.load(fh)

    for section, values in data.items():
        if section not in _SECTIONS:
            cfg.warnings.append(f"unknown config section [{section}] ignored")
            continue
        if not isinstance(values, dict):
            cfg.warnings.append(f"config section [{section}] is not a table; ignored")
            continue
        _apply_section(getattr(cfg, section), values, section, cfg.warnings)

    cfg.source = path
    return cfg


DEFAULT_CONFIG_TOML = f"""\
# mullvad-optimizer configuration
# CLI flags always override values set here.

[relays]
# Where to fetch the relay list, and how long to cache it locally.
url = "{RELAY_API_URL}"
cache_ttl_minutes = 60
# Relay types to consider ("wireguard", "bridge").
types = ["wireguard"]
active_only = true

[filters]
# Whitelist/blacklist glob patterns matched (case-insensitively) against
# hostname, country code/name, city code/name, and provider.
# include = ["se-*", "Germany", "31173"]   # keep only matching relays
# exclude = ["us-nyc-*", "Quadranet"]      # drop matching relays
include = []
exclude = []
# Shorthand property filters (combined with include/exclude):
countries = []          # e.g. ["se", "de", "us"]
cities = []             # e.g. ["got", "New York"]
providers = []          # e.g. ["31173", "DataPacket"]
owned_only = false      # only relays owned by Mullvad
min_port_speed = 0      # minimum relay port speed in Gbps (e.g. 10)
require_daita = false   # only DAITA-capable relays

[ping]
# Stage 1: cheap ICMP sweep across every matching relay.
backend = "auto"        # "auto", "icmp" (in-process sockets), or "system" (ping binary)
concurrency = 128
count = 3
interval_ms = 200
timeout_ms = 1000

[refine]
# Stage 2: longer probe of the stage-1 leaders to measure jitter and loss.
top = 20                # how many stage-1 leaders to refine
count = 10
interval_ms = 150
timeout_ms = 1500
concurrency = 16

[bandwidth]
# Stage 3 (optional): connect through each finalist and measure real download
# throughput. Requires the Mullvad daemon; changes and restores the active relay.
enabled = false
top = 5
url = "{DEFAULT_BANDWIDTH_URL}"
duration_s = 8.0
connect_timeout_s = 45.0
settle_s = 1.0
# Fast-fail: stop bandwidth tests early for relays that are clearly slower than
# the best throughput seen so far in this run. After the first relay completes a
# full test, subsequent relays are compared against the best. If a relay's
# throughput stays below fast_fail_ratio of the best for fast_fail_sustained_s
# seconds (after fast_fail_min_observations_s of warm-up), the test stops.
fast_fail = false
fast_fail_ratio = 0.5            # stop if throughput < 50% of best
fast_fail_min_observations_s = 2.0  # minimum warm-up before fast-fail can trigger
fast_fail_sustained_s = 2.0      # how long throughput must stay below the ratio

[score]
# effective_latency = rtt_avg + jitter_weight*jitter + loss_weight_ms*loss_pct
# With bandwidth results, latency and throughput are normalized 0..1 and
# combined as latency_weight*latency - bandwidth_weight*throughput (lower wins).
latency_weight = 1.0
jitter_weight = 0.5
loss_weight_ms = 5.0
bandwidth_weight = 1.0
"""

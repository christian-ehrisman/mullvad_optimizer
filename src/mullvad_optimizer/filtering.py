"""Whitelist/blacklist and property filtering of relays."""

from __future__ import annotations

from fnmatch import fnmatch

from .config import Config, FiltersConfig
from .models import Relay


def _match_fields(relay: Relay) -> tuple[str, ...]:
    return (
        relay.hostname,
        relay.country_code,
        relay.country_name,
        relay.city_code,
        relay.city_name,
        relay.provider,
    )


def pattern_matches(relay: Relay, pattern: str) -> bool:
    """Case-insensitive glob match against any identifying relay field."""
    pat = pattern.lower()
    return any(fnmatch(f.lower(), pat) for f in _match_fields(relay))


def _in_list(value_pairs: tuple[str, ...], wanted: list[str]) -> bool:
    lowered = {w.lower() for w in wanted}
    return any(v.lower() in lowered for v in value_pairs)


def apply_filters(relays: list[Relay], cfg: Config) -> list[Relay]:
    f: FiltersConfig = cfg.filters
    types = {t.lower() for t in cfg.relays.types}
    out: list[Relay] = []
    for r in relays:
        if types and r.type.lower() not in types:
            continue
        if cfg.relays.active_only and not r.active:
            continue
        if f.countries and not _in_list((r.country_code, r.country_name), f.countries):
            continue
        if f.cities and not _in_list((r.city_code, r.city_name), f.cities):
            continue
        if f.providers and not any(fnmatch(r.provider.lower(), p.lower()) for p in f.providers):
            continue
        if f.owned_only and not r.owned:
            continue
        if f.min_port_speed and r.network_port_speed < f.min_port_speed:
            continue
        if f.require_daita and not r.daita:
            continue
        if f.include and not any(pattern_matches(r, p) for p in f.include):
            continue
        if f.exclude and any(pattern_matches(r, p) for p in f.exclude):
            continue
        out.append(r)
    return out

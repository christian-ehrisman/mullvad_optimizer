from conftest import make_relay

from mullvad_optimizer.config import Config
from mullvad_optimizer.filtering import apply_filters, pattern_matches


def _relays():
    return [
        make_relay(),
        make_relay(hostname="de-fra-wg-001", country_code="de", country_name="Germany",
                   city_code="fra", city_name="Frankfurt", provider="DataPacket",
                   owned=False, network_port_speed=1, daita=False),
        make_relay(hostname="us-nyc-wg-301", country_code="us", country_name="USA",
                   city_code="nyc", city_name="New York, NY", provider="Quadranet",
                   owned=False, active=False),
        make_relay(hostname="se-sto-br-001", city_code="sto", city_name="Stockholm",
                   type="bridge"),
    ]


def test_defaults_keep_active_wireguard_only():
    got = apply_filters(_relays(), Config())
    assert [r.hostname for r in got] == ["se-got-wg-001", "de-fra-wg-001"]


def test_country_filter_matches_code_and_name():
    cfg = Config()
    cfg.filters.countries = ["germany"]
    assert [r.hostname for r in apply_filters(_relays(), cfg)] == ["de-fra-wg-001"]
    cfg.filters.countries = ["SE"]
    assert [r.hostname for r in apply_filters(_relays(), cfg)] == ["se-got-wg-001"]


def test_include_whitelist_glob():
    cfg = Config()
    cfg.filters.include = ["se-*"]
    assert [r.hostname for r in apply_filters(_relays(), cfg)] == ["se-got-wg-001"]


def test_exclude_blacklist_wins_over_include():
    cfg = Config()
    cfg.filters.include = ["*wg*"]
    cfg.filters.exclude = ["Germany"]
    assert [r.hostname for r in apply_filters(_relays(), cfg)] == ["se-got-wg-001"]


def test_property_filters():
    cfg = Config()
    cfg.filters.owned_only = True
    assert [r.hostname for r in apply_filters(_relays(), cfg)] == ["se-got-wg-001"]

    cfg = Config()
    cfg.filters.min_port_speed = 10
    assert [r.hostname for r in apply_filters(_relays(), cfg)] == ["se-got-wg-001"]

    cfg = Config()
    cfg.filters.require_daita = True
    assert [r.hostname for r in apply_filters(_relays(), cfg)] == ["se-got-wg-001"]


def test_pattern_matches_is_case_insensitive():
    r = make_relay()
    assert pattern_matches(r, "SWEDEN")
    assert pattern_matches(r, "se-got-*")
    assert pattern_matches(r, "31173")
    assert not pattern_matches(r, "norway")

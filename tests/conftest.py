import pytest

from mullvad_optimizer.models import Relay


def make_relay(**overrides) -> Relay:
    base = dict(
        hostname="se-got-wg-001",
        country_code="se",
        country_name="Sweden",
        city_code="got",
        city_name="Gothenburg",
        fqdn="se-got-wg-001.relays.mullvad.net",
        active=True,
        owned=True,
        provider="31173",
        ipv4_addr_in="185.213.154.68",
        type="wireguard",
        network_port_speed=10,
        daita=True,
    )
    base.update(overrides)
    return Relay(**base)


@pytest.fixture
def relay() -> Relay:
    return make_relay()

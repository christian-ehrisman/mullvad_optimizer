from conftest import make_relay

from mullvad_optimizer.probe import _system_ping_args, parse_ping_output

MACOS_OUTPUT = """\
PING 185.213.154.68 (185.213.154.68): 56 data bytes

--- 185.213.154.68 ping statistics ---
3 packets transmitted, 3 packets received, 0.0% packet loss
round-trip min/avg/max/stddev = 11.297/12.055/13.190/0.816 ms
"""

LINUX_OUTPUT = """\
PING 185.213.154.68 (185.213.154.68) 56(84) bytes of data.

--- 185.213.154.68 ping statistics ---
3 packets transmitted, 2 received, 33.3333% packet loss, time 402ms
rtt min/avg/max/mdev = 11.297/12.055/13.190/0.816 ms
"""

DEAD_OUTPUT = """\
PING 10.255.255.1 (10.255.255.1): 56 data bytes

--- 10.255.255.1 ping statistics ---
3 packets transmitted, 0 packets received, 100.0% packet loss
"""


def test_parse_macos_output(relay):
    r = parse_ping_output(relay, 3, MACOS_OUTPUT)
    assert r.alive
    assert r.received == 3
    assert r.loss_pct == 0.0
    assert r.rtt_avg == 12.055
    assert r.jitter == 0.816


def test_parse_linux_output_with_loss(relay):
    r = parse_ping_output(relay, 3, LINUX_OUTPUT)
    assert r.alive
    assert r.received == 2
    assert round(r.loss_pct, 1) == 33.3
    assert r.rtt_min == 11.297
    assert r.rtt_max == 13.190


def test_parse_unreachable(relay):
    r = parse_ping_output(relay, 3, DEAD_OUTPUT)
    assert not r.alive
    assert r.loss_pct == 100.0
    assert r.error == "unreachable"


def test_system_ping_args_have_host_and_count():
    args, deadline = _system_ping_args("1.2.3.4", 3, 1000, 200)
    assert args[0] == "ping"
    assert args[-1] == "1.2.3.4"
    assert "3" in args
    assert deadline >= 3

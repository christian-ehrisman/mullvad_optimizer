from mullvad_optimizer.mullvad_cli import parse_location_args

CITY_OUTPUT = """\
Generic constraints
    Location:               city nyc, us
    Provider(s):            any
"""

COUNTRY_OUTPUT = """\
Generic constraints
    Location:               country se
"""

HOSTNAME_OUTPUT = """\
Generic constraints
    Location:               hostname se-got-wg-004
"""


def test_parse_city_constraint():
    assert parse_location_args(CITY_OUTPUT) == ["us", "nyc"]


def test_parse_country_constraint():
    assert parse_location_args(COUNTRY_OUTPUT) == ["se"]


def test_parse_hostname_constraint():
    assert parse_location_args(HOSTNAME_OUTPUT) == ["se-got-wg-004"]


def test_parse_missing_location_returns_none():
    assert parse_location_args("Generic constraints\n    Provider(s): any\n") is None
    assert parse_location_args("") is None

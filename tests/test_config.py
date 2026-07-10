from pathlib import Path

import pytest

from mullvad_optimizer.config import DEFAULT_CONFIG_TOML, load_config


def test_defaults_without_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("MULLVAD_OPTIMIZER_CONFIG", raising=False)
    cfg = load_config()
    assert cfg.source is None
    assert cfg.ping.concurrency == 128
    assert cfg.relays.types == ["wireguard"]
    assert cfg.bandwidth.enabled is False


def test_file_values_override_defaults(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text(
        """
[ping]
concurrency = 32
count = 5

[filters]
countries = ["se", "de"]
exclude = ["*-nyc-*"]

[bandwidth]
enabled = true
top = 3
"""
    )
    cfg = load_config(p)
    assert cfg.source == p
    assert cfg.ping.concurrency == 32
    assert cfg.ping.count == 5
    assert cfg.ping.timeout_ms == 1000  # untouched default
    assert cfg.filters.countries == ["se", "de"]
    assert cfg.filters.exclude == ["*-nyc-*"]
    assert cfg.bandwidth.enabled is True
    assert cfg.bandwidth.top == 3


def test_unknown_keys_warn_but_load(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text("[ping]\nbogus = 1\n\n[nonsense]\nx = 2\n")
    cfg = load_config(p)
    assert len(cfg.warnings) == 2
    assert cfg.ping.count == 3


def test_explicit_missing_path_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nope.toml")


def test_example_config_matches_default_template():
    example = Path(__file__).resolve().parent.parent / "examples" / "config.toml"
    assert example.read_text() == DEFAULT_CONFIG_TOML, (
        "examples/config.toml is out of date; regenerate with "
        "`mvopt config init --force --path examples/config.toml`"
    )


def test_default_template_parses_to_defaults(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text(DEFAULT_CONFIG_TOML)
    cfg = load_config(p)
    assert not cfg.warnings
    assert cfg.ping.concurrency == 128
    assert cfg.refine.top == 20

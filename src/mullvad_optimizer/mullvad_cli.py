"""Thin wrapper around the `mullvad` command-line client."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass


class MullvadError(RuntimeError):
    pass


def _run(*args: str, timeout: float = 30, check: bool = True) -> str:
    try:
        proc = subprocess.run(
            ["mullvad", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise MullvadError("mullvad CLI not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise MullvadError(f"mullvad {' '.join(args)} timed out after {timeout}s") from exc
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise MullvadError(f"mullvad {' '.join(args)} failed: {detail}")
    return proc.stdout


def available() -> bool:
    return shutil.which("mullvad") is not None


def cli_version() -> str | None:
    try:
        for line in _run("version", timeout=10).splitlines():
            if ":" in line:
                return line.split(":", 1)[1].strip()
    except MullvadError:
        return None
    return None


def daemon_status() -> dict:
    """Tunnel state as parsed `mullvad status -j`; raises if daemon unreachable."""
    out = _run("status", "-j", timeout=10)
    try:
        return json.loads(out)
    except ValueError as exc:
        raise MullvadError(f"could not parse mullvad status output: {out!r}") from exc


def is_connected(status: dict | None = None) -> bool:
    status = status or daemon_status()
    return status.get("state") == "connected"


def connected_hostname(status: dict | None = None) -> str | None:
    status = status or daemon_status()
    location = (status.get("details") or {}).get("location") or {}
    return location.get("hostname")


def relay_get_text() -> str:
    return _run("relay", "get", timeout=10)


def parse_location_args(relay_get_output: str) -> list[str] | None:
    """Extract `relay set location` args from `mullvad relay get` output.

    Handles constraint forms like "country se", "city nyc, us", and
    "hostname se-got-wg-004". Returns None if no location line is found.
    """
    location = None
    for line in relay_get_output.splitlines():
        stripped = line.strip()
        if stripped.startswith("Location:"):
            location = stripped.split(":", 1)[1].strip()
            break
    if not location:
        return None

    country = city = hostname = None
    for part in (p.strip() for p in location.split(",")):
        tokens = part.split(None, 1)
        if len(tokens) == 2 and tokens[0] in ("country", "city", "hostname"):
            if tokens[0] == "country":
                country = tokens[1]
            elif tokens[0] == "city":
                city = tokens[1]
            else:
                hostname = tokens[1]
        elif len(tokens) == 1 and tokens[0]:
            country = tokens[0]
    args = [a for a in (country, city, hostname) if a]
    return args or None


def set_location(*args: str) -> None:
    _run("relay", "set", "location", *args, timeout=15)


def connect(wait: bool = True, timeout: float = 60) -> None:
    _run("connect", *(["-w"] if wait else []), timeout=timeout)


def reconnect(wait: bool = True, timeout: float = 60) -> None:
    _run("reconnect", *(["-w"] if wait else []), timeout=timeout)


def disconnect() -> None:
    _run("disconnect", timeout=30)


@dataclass
class SavedState:
    """Relay constraint and connection state captured before bandwidth tests."""

    location_args: list[str] | None
    was_connected: bool


def capture_state() -> SavedState:
    return SavedState(
        location_args=parse_location_args(relay_get_text()),
        was_connected=is_connected(),
    )


def restore_state(state: SavedState, connect_timeout: float = 60) -> str | None:
    """Restore relay constraint and connection state; returns a warning or None."""
    warning = None
    if state.location_args:
        set_location(*state.location_args)
    else:
        warning = "could not parse previous relay constraint; leaving relay as-is"
    if state.was_connected:
        reconnect(wait=True, timeout=connect_timeout)
    else:
        disconnect()
    return warning

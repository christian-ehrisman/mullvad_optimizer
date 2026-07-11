"""Typer CLI: test, apply, list, doctor, config."""

from __future__ import annotations

import asyncio
import json as jsonlib
from pathlib import Path
from typing import Annotated, Optional

import typer

from . import __version__, mullvad_cli
from .config import (
    DEFAULT_CONFIG_TOML,
    Config,
    default_config_path,
    load_config,
)
from .filtering import apply_filters
from .models import Relay
from .pipeline import run_pipeline
from .probe import detect_backend
from .relays import RelayFetchError, get_relays
from .render import (
    RichHooks,
    console,
    err_console,
    make_progress,
    relays_table,
    render_doctor,
    render_report,
)

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}

app = typer.Typer(
    name="mullvad-optimizer",
    context_settings=CONTEXT_SETTINGS,
    no_args_is_help=True,
    rich_markup_mode="rich",
    add_completion=False,
    help=(
        "Find the fastest Mullvad relays with tiered testing: a cheap ping sweep, "
        "a refining probe of the leaders, and (optionally) real bandwidth tests "
        "through the tunnel."
    ),
)
config_app = typer.Typer(
    context_settings=CONTEXT_SETTINGS, no_args_is_help=True, help="Manage the config file."
)
app.add_typer(config_app, name="config")


def _version_callback(value: bool) -> None:
    if value:
        print(f"mullvad-optimizer {__version__}")
        raise typer.Exit()


SUPPORTED_COMPLETION_SHELLS = ("fish",)
_PROG_NAMES = ("mvopt", "mullvad-optimizer")


def _install_shell_callback(value: str | None) -> None:
    if value is None:
        return
    shell = value.lower()
    if shell not in SUPPORTED_COMPLETION_SHELLS:
        err_console.print(
            f"[bold red]error:[/bold red] unsupported shell '{value}' — "
            f"currently only {', '.join(SUPPORTED_COMPLETION_SHELLS)} is supported"
        )
        raise typer.Exit(1)
    from typer._completion_shared import install

    for prog in _PROG_NAMES:
        _shell, path = install(shell=shell, prog_name=prog)
        console.print(f"[green]✓[/green] installed {shell} completions: {path}")
    console.print("[dim]open a new fish session (or `exec fish`) to pick them up[/dim]")
    raise typer.Exit()


@app.callback()
def _main(
    version: Annotated[
        bool,
        typer.Option(
            "--version", "-V", callback=_version_callback, is_eager=True,
            help="Show version and exit.",
        ),
    ] = False,
    install_shell: Annotated[
        Optional[str],
        typer.Option(
            "--install-shell", metavar="SHELL",
            callback=_install_shell_callback, is_eager=True,
            help="Install shell completions and exit (currently only 'fish').",
            show_default=False,
        ),
    ] = None,
) -> None:
    pass


# ---------------------------------------------------------------- shared bits

ConfigOpt = Annotated[
    Optional[Path],
    typer.Option("--config", "-C", help="Path to a config TOML file.", show_default=False),
]
JsonOpt = Annotated[bool, typer.Option("--json", "-j", help="Emit JSON on stdout.")]
RefreshOpt = Annotated[bool, typer.Option("--refresh", "-r", help="Bypass the relay list cache.")]

CountryOpt = Annotated[
    Optional[list[str]],
    typer.Option("--country", "-c", help="Only this country (code or name; repeatable).", show_default=False),
]
CityOpt = Annotated[
    Optional[list[str]],
    typer.Option("--city", help="Only this city (code or name; repeatable).", show_default=False),
]
ProviderOpt = Annotated[
    Optional[list[str]],
    typer.Option("--provider", "-p", help="Only this hosting provider (glob; repeatable).", show_default=False),
]
IncludeOpt = Annotated[
    Optional[list[str]],
    typer.Option(
        "--include", "-i",
        help="Whitelist glob matched against hostname/country/city/provider (repeatable).",
        show_default=False,
    ),
]
ExcludeOpt = Annotated[
    Optional[list[str]],
    typer.Option(
        "--exclude", "-x",
        help="Blacklist glob matched against hostname/country/city/provider (repeatable).",
        show_default=False,
    ),
]
OwnedOpt = Annotated[
    Optional[bool], typer.Option("--owned/--any-ownership", help="Only Mullvad-owned relays.", show_default=False)
]
MinSpeedOpt = Annotated[
    Optional[int], typer.Option("--min-speed", help="Minimum relay port speed in Gbps.", show_default=False)
]
DaitaOpt = Annotated[
    Optional[bool], typer.Option("--daita/--no-daita", help="Only DAITA-capable relays.", show_default=False)
]
FastFailOpt = Annotated[
    Optional[bool],
    typer.Option(
        "--fast-fail/--no-fast-fail",
        help="Stop bandwidth tests early for relays clearly slower than the best seen so far.",
        show_default="config: off",
    ),
]


def _load_config_or_exit(path: Path | None) -> Config:
    try:
        cfg = load_config(path)
    except FileNotFoundError as exc:
        err_console.print(f"[bold red]error:[/bold red] {exc}")
        raise typer.Exit(1)
    except (OSError, ValueError) as exc:
        err_console.print(f"[bold red]error:[/bold red] could not read config: {exc}")
        raise typer.Exit(1)
    for warning in cfg.warnings:
        err_console.print(f"[yellow]warning:[/yellow] {warning}")
    return cfg


def _merge_filter_flags(
    cfg: Config,
    countries: list[str] | None,
    cities: list[str] | None,
    providers: list[str] | None,
    include: list[str] | None,
    exclude: list[str] | None,
    owned: bool | None,
    min_speed: int | None,
    daita: bool | None,
) -> None:
    f = cfg.filters
    if countries:
        f.countries = countries
    if cities:
        f.cities = cities
    if providers:
        f.providers = providers
    if include:
        f.include = include
    if exclude:
        f.exclude = exclude
    if owned is not None:
        f.owned_only = owned
    if min_speed is not None:
        f.min_port_speed = min_speed
    if daita is not None:
        f.require_daita = daita


def _gather_relays(cfg: Config, refresh: bool) -> list[Relay]:
    try:
        relays, source = get_relays(cfg, refresh=refresh)
    except RelayFetchError as exc:
        err_console.print(f"[bold red]error:[/bold red] {exc}")
        raise typer.Exit(1)
    if source == "stale-cache":
        err_console.print("[yellow]warning:[/yellow] relay API unreachable; using stale cached list")
    filtered = apply_filters(relays, cfg)
    if not filtered:
        err_console.print(
            f"[bold red]error:[/bold red] no relays match the current filters "
            f"({len(relays)} known relays)"
        )
        raise typer.Exit(2)
    return filtered


def _require_mullvad(need_daemon: bool) -> None:
    if not mullvad_cli.available():
        err_console.print(
            "[bold red]error:[/bold red] the mullvad CLI is required but was not found on PATH.\n"
            "Install the Mullvad app: https://mullvad.net/download"
        )
        raise typer.Exit(1)
    if need_daemon:
        try:
            mullvad_cli.daemon_status()
        except mullvad_cli.MullvadError as exc:
            err_console.print(
                f"[bold red]error:[/bold red] the Mullvad daemon is not responding: {exc}"
            )
            raise typer.Exit(1)


# ------------------------------------------------------------------ commands


def _run_test(
    *,
    config_path: Path | None,
    countries: list[str] | None,
    cities: list[str] | None,
    providers: list[str] | None,
    include: list[str] | None,
    exclude: list[str] | None,
    owned: bool | None,
    min_speed: int | None,
    daita: bool | None,
    top: int | None,
    bandwidth: bool | None,
    bandwidth_top: int | None,
    fast_fail: bool | None,
    apply: bool,
    limit: int,
    refresh: bool,
    json_out: bool,
) -> None:
    cfg = _load_config_or_exit(config_path)
    _merge_filter_flags(cfg, countries, cities, providers, include, exclude, owned, min_speed, daita)
    refine_top = top if top is not None else cfg.refine.top
    run_bandwidth = bandwidth if bandwidth is not None else cfg.bandwidth.enabled
    bw_top = bandwidth_top if bandwidth_top is not None else cfg.bandwidth.top
    if fast_fail is not None:
        cfg.bandwidth.fast_fail = fast_fail

    _require_mullvad(need_daemon=run_bandwidth or apply)
    relays = _gather_relays(cfg, refresh)

    progress = make_progress()
    try:
        with progress:
            report = asyncio.run(
                run_pipeline(
                    cfg,
                    relays,
                    bandwidth=run_bandwidth,
                    bandwidth_top=bw_top,
                    refine_top=refine_top,
                    apply=apply,
                    hooks=RichHooks(progress),
                )
            )
    except KeyboardInterrupt:
        err_console.print("\n[yellow]interrupted[/yellow]")
        raise typer.Exit(130)
    except (RuntimeError, mullvad_cli.MullvadError) as exc:
        err_console.print(f"[bold red]error:[/bold red] {exc}")
        raise typer.Exit(1)

    if json_out:
        print(jsonlib.dumps(report.to_dict(), indent=2))
    else:
        render_report(report, limit)
    if report.best is None:
        raise typer.Exit(2)


@app.command()
def test(
    countries: CountryOpt = None,
    cities: CityOpt = None,
    providers: ProviderOpt = None,
    include: IncludeOpt = None,
    exclude: ExcludeOpt = None,
    owned: OwnedOpt = None,
    min_speed: MinSpeedOpt = None,
    daita: DaitaOpt = None,
    top: Annotated[
        Optional[int],
        typer.Option("--top", "-n", help="Stage-1 leaders to refine in stage 2.", show_default="config: 20"),
    ] = None,
    bandwidth: Annotated[
        Optional[bool],
        typer.Option(
            "--bandwidth/--no-bandwidth", "-b",
            help="Run stage-3 bandwidth tests through the tunnel (changes and restores the active relay).",
            show_default="config: off",
        ),
    ] = None,
    bandwidth_top: Annotated[
        Optional[int],
        typer.Option("--bandwidth-top", "-k", help="Finalists to bandwidth-test.", show_default="config: 5"),
    ] = None,
    fast_fail: FastFailOpt = None,
    apply: Annotated[
        bool, typer.Option("--apply", help="Set and connect to the best relay when done.")
    ] = False,
    limit: Annotated[
        int, typer.Option("--limit", "-l", help="Rows to show in the results table.")
    ] = 20,
    refresh: RefreshOpt = False,
    json_out: JsonOpt = False,
    config_path: ConfigOpt = None,
) -> None:
    """Rank relays: ping sweep → refine leaders → optional bandwidth tests."""
    _run_test(
        config_path=config_path,
        countries=countries, cities=cities, providers=providers,
        include=include, exclude=exclude,
        owned=owned, min_speed=min_speed, daita=daita,
        top=top, bandwidth=bandwidth, bandwidth_top=bandwidth_top,
        fast_fail=fast_fail,
        apply=apply, limit=limit, refresh=refresh, json_out=json_out,
    )


@app.command()
def apply(
    countries: CountryOpt = None,
    cities: CityOpt = None,
    providers: ProviderOpt = None,
    include: IncludeOpt = None,
    exclude: ExcludeOpt = None,
    owned: OwnedOpt = None,
    min_speed: MinSpeedOpt = None,
    daita: DaitaOpt = None,
    top: Annotated[
        Optional[int],
        typer.Option("--top", "-n", help="Stage-1 leaders to refine in stage 2.", show_default="config: 20"),
    ] = None,
    bandwidth: Annotated[
        Optional[bool],
        typer.Option(
            "--bandwidth/--no-bandwidth", "-b",
            help="Also run bandwidth tests before choosing.", show_default="config: off",
        ),
    ] = None,
    bandwidth_top: Annotated[
        Optional[int],
        typer.Option("--bandwidth-top", "-k", help="Finalists to bandwidth-test.", show_default="config: 5"),
    ] = None,
    fast_fail: FastFailOpt = None,
    limit: Annotated[
        int, typer.Option("--limit", "-l", help="Rows to show in the results table.")
    ] = 20,
    refresh: RefreshOpt = False,
    json_out: JsonOpt = False,
    config_path: ConfigOpt = None,
) -> None:
    """Run the tests, then set and connect to the winning relay."""
    _run_test(
        config_path=config_path,
        countries=countries, cities=cities, providers=providers,
        include=include, exclude=exclude,
        owned=owned, min_speed=min_speed, daita=daita,
        top=top, bandwidth=bandwidth, bandwidth_top=bandwidth_top,
        fast_fail=fast_fail,
        apply=True, limit=limit, refresh=refresh, json_out=json_out,
    )


_LIST_SORT_KEYS = {
    "hostname": lambda r: r.hostname,
    "country": lambda r: (r.country_name, r.city_name, r.hostname),
    "city": lambda r: (r.city_name, r.hostname),
    "provider": lambda r: (r.provider, r.hostname),
    "speed": lambda r: (-r.network_port_speed, r.hostname),
}


@app.command("list")
def list_relays(
    countries: CountryOpt = None,
    cities: CityOpt = None,
    providers: ProviderOpt = None,
    include: IncludeOpt = None,
    exclude: ExcludeOpt = None,
    owned: OwnedOpt = None,
    min_speed: MinSpeedOpt = None,
    daita: DaitaOpt = None,
    relay_type: Annotated[
        Optional[list[str]],
        typer.Option("--type", "-t", help="Relay type: wireguard, bridge (repeatable).", show_default="config: wireguard"),
    ] = None,
    all_relays: Annotated[
        bool, typer.Option("--all", "-a", help="Include inactive relays.")
    ] = False,
    sort: Annotated[
        str, typer.Option("--sort", "-s", help=f"Sort by: {', '.join(_LIST_SORT_KEYS)}.")
    ] = "country",
    refresh: RefreshOpt = False,
    json_out: JsonOpt = False,
    config_path: ConfigOpt = None,
) -> None:
    """List relays that match the filters (no testing)."""
    if sort not in _LIST_SORT_KEYS:
        err_console.print(f"[bold red]error:[/bold red] unknown sort key '{sort}'")
        raise typer.Exit(1)
    cfg = _load_config_or_exit(config_path)
    _merge_filter_flags(cfg, countries, cities, providers, include, exclude, owned, min_speed, daita)
    if relay_type:
        cfg.relays.types = relay_type
    if all_relays:
        cfg.relays.active_only = False
    relays = sorted(_gather_relays(cfg, refresh), key=_LIST_SORT_KEYS[sort])
    if json_out:
        print(jsonlib.dumps([r.to_dict() for r in relays], indent=2))
    else:
        console.print(relays_table(relays))
        console.print(f"[dim]{len(relays)} relays[/dim]")


@app.command()
def doctor(
    json_out: JsonOpt = False,
    config_path: ConfigOpt = None,
) -> None:
    """Check that everything this tool needs actually works."""
    cfg = _load_config_or_exit(config_path)
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str, critical: bool = True) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail, "critical": critical})

    if mullvad_cli.available():
        version = mullvad_cli.cli_version()
        add("mullvad CLI", True, f"version {version}" if version else "found on PATH")
    else:
        add("mullvad CLI", False, "not found on PATH — install from https://mullvad.net/download")

    try:
        status = mullvad_cli.daemon_status()
        add("mullvad daemon", True, f"state: {status.get('state', 'unknown')}")
    except mullvad_cli.MullvadError as exc:
        add("mullvad daemon", False, str(exc))

    try:
        relays, source = get_relays(cfg, refresh=False)
        add("relay list", True, f"{len(relays)} relays ({source})")
    except RelayFetchError as exc:
        add("relay list", False, str(exc))

    try:
        backend = detect_backend(cfg.ping.backend)
        detail = (
            "in-process ICMP sockets (fast path)"
            if backend == "icmp"
            else "system ping fallback"
        )
        add("ping backend", True, detail)
    except RuntimeError as exc:
        add("ping backend", False, str(exc))

    if cfg.source:
        add("config file", True, str(cfg.source), critical=False)
    else:
        add("config file", True, f"using defaults (no file at {default_config_path()})", critical=False)

    healthy = all(c["ok"] for c in checks if c["critical"])
    if json_out:
        print(jsonlib.dumps({"healthy": healthy, "checks": checks}, indent=2))
    else:
        render_doctor(checks)
        if healthy:
            console.print("[bold green]✓ ready to optimize[/bold green]")
        else:
            console.print("[bold red]✗ problems found[/bold red]")
    if not healthy:
        raise typer.Exit(1)


@config_app.command("init")
def config_init(
    path: Annotated[
        Optional[Path],
        typer.Option("--path", help="Where to write the config file.", show_default=False),
    ] = None,
    force: Annotated[bool, typer.Option("--force", "-f", help="Overwrite an existing file.")] = False,
) -> None:
    """Write a fully commented default config file."""
    target = path or default_config_path()
    if target.exists() and not force:
        err_console.print(f"[bold red]error:[/bold red] {target} already exists (use --force to overwrite)")
        raise typer.Exit(1)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(DEFAULT_CONFIG_TOML)
    console.print(f"[green]✓[/green] wrote {target}")


@config_app.command("show")
def config_show(
    json_out: JsonOpt = False,
    config_path: ConfigOpt = None,
) -> None:
    """Show the effective configuration (defaults merged with the config file)."""
    from dataclasses import asdict

    cfg = _load_config_or_exit(config_path)
    data = {
        section: asdict(getattr(cfg, section))
        for section in ("relays", "filters", "ping", "refine", "bandwidth", "score")
    }
    meta = {"source": str(cfg.source) if cfg.source else None}
    if json_out:
        print(jsonlib.dumps({**meta, **data}, indent=2))
    else:
        console.print(f"[dim]source: {meta['source'] or 'built-in defaults'}[/dim]")
        console.print_json(jsonlib.dumps(data))


@config_app.command("path")
def config_path_cmd() -> None:
    """Print the default config file path."""
    print(default_config_path())


def main() -> None:
    # With add_completion=False typer never registers its shell-completion
    # classes, but the scripts written by --install-shell invoke them at
    # runtime (via _MVOPT_COMPLETE), so register them explicitly.
    from typer._completion_classes import completion_init

    completion_init()
    app()


if __name__ == "__main__":
    main()

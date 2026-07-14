# mullvad-optimizer

Find the fastest Mullvad VPN relay and optionally switch to it. Testing runs in
three stages:

1. **Ping sweep** — every relay matching your filters gets pinged concurrently
   via ICMP (in-process sockets when the OS allows it, otherwise the system
   `ping` binary). Hundreds of relays finish in seconds.
2. **Refine** — the top N leaders (default 20) get a longer probe to measure
   stable latency, jitter, and packet loss.
3. **Bandwidth** (optional) — the top K finalists (default 5) are connected
   through the Mullvad daemon and a download test runs over the tunnel. Your
   previous relay constraint and connection state are restored afterwards
   unless you asked to apply the winner.

Ranking uses an *effective latency* — `rtt_avg + jitter_weight·jitter +
loss_weight·loss%` — and, when bandwidth was measured, a normalized
latency/throughput blend. All weights are configurable.

## Requirements

- Python ≥ 3.11
- The [Mullvad app/CLI](https://mullvad.net/download) installed (`mullvad` on
  PATH). `mvopt doctor` verifies everything.

## Install

Not yet on PyPI. Install from the GitHub repo with [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/cehrisman/mullvad-optimizer
```

Or clone and run in-place:

```sh
git clone https://github.com/cehrisman/mullvad-optimizer
cd mullvad-optimizer
uv sync
uv run mvopt --help
```

Homebrew (from a checkout):

```sh
brew install ./Formula/mullvad-optimizer.rb
```

Two entry points are installed: `mullvad-optimizer` and the short alias `mvopt`.

### Shell completions

```sh
mvopt --install-shell fish
```

Writes completion scripts for both entry points to
`~/.config/fish/completions/`. Only fish is supported for now.

## Usage

```sh
mvopt doctor                     # verify mullvad CLI, daemon, API, ping backend
mvopt test                       # ping sweep + refine, show ranked table
mvopt test -c se -c de           # only Sweden and Germany
mvopt test --owned --min-speed 10
mvopt test -b                    # include bandwidth tests of the top 5
mvopt test -b --apply            # ...and connect to the winner
mvopt apply                      # test, then set + connect the best relay
mvopt list -c us --sort speed    # browse relays without testing
mvopt test --json | jq '.best.hostname'
```

Every command accepts `--json/-j` for machine-readable output (progress goes to
stderr, so piping stays clean), `--config/-C` for an alternate config file, and
`-h/--help`.

### Filtering

Whitelist (`--include/-i`) and blacklist (`--exclude/-x`) take case-insensitive
glob patterns matched against hostname, country code/name, city code/name, and
provider. Blacklist always wins. Shorthand property filters are also available:
`--country/-c`, `--city`, `--provider/-p`, `--owned`, `--min-speed`, `--daita`.

```sh
mvopt test -i 'se-*' -i 'de-*' -x '*-ovpn-*' -x Quadranet
```

## Configuration

```sh
mvopt config init    # write a fully commented default config
mvopt config show    # effective config (defaults + file)
mvopt config path    # ~/.config/mullvad-optimizer/config.toml
```

Config lives at `~/.config/mullvad-optimizer/config.toml` (respects
`$XDG_CONFIG_HOME`; override per-invocation with `--config` or
`$MULLVAD_OPTIMIZER_CONFIG`). CLI flags always override config values. A fully
commented example showing every option — filters, ping/refine/bandwidth stage
tuning, scoring weights, relay-list caching — is in
[examples/config.toml](examples/config.toml) (identical to what
`mvopt config init` writes).

## Development

```sh
uv sync
uv run pytest
uv run mvopt doctor
```

The relay list comes from Mullvad's public API and is cached for an hour under
`~/.cache/mullvad-optimizer/` (bypass with `--refresh/-r`).

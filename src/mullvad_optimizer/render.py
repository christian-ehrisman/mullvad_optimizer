"""Rich terminal output: progress, tables, and panels.

All progress/status goes to stderr so stdout stays clean for --json piping.
"""

from __future__ import annotations

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table
from rich.text import Text

from .models import PipelineReport, Relay, RelayResult

console = Console()
err_console = Console(stderr=True)


def make_progress() -> Progress:
    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(bar_width=30),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        console=err_console,
        transient=True,
    )


class RichHooks:
    """Pipeline progress hooks backed by a rich Progress instance."""

    def __init__(self, progress: Progress):
        self.progress = progress
        self.tasks: dict[str, int] = {}

    def stage_start(self, stage: str, total: int, description: str) -> None:
        self.tasks[stage] = self.progress.add_task(f"[bold]{description}[/bold]", total=total)

    def advance(self, stage: str) -> None:
        self.progress.advance(self.tasks[stage])

    def stage_done(self, stage: str, note: str | None = None) -> None:
        if stage == "bandwidth" and "bw_download" in self.tasks:
            self.progress.remove_task(self.tasks.pop("bw_download"))
        if note:
            self.progress.console.print(f"[dim]{note}[/dim]")

    def note(self, message: str) -> None:
        self.progress.console.print(f"[dim]• {message}[/dim]")

    def bandwidth_start(self, hostname: str, duration_s: float) -> None:
        description = f"  ↓ {hostname} [dim]connecting…[/dim]"
        if "bw_download" not in self.tasks:
            self.tasks["bw_download"] = self.progress.add_task(description, total=duration_s)
        else:
            self.progress.reset(self.tasks["bw_download"], total=duration_s, description=description)

    def bandwidth_tick(self, hostname: str, mbps: float, seconds: float) -> None:
        self.progress.update(
            self.tasks["bw_download"],
            completed=seconds,
            description=f"  ↓ {hostname} [bold magenta]{mbps:,.1f} Mbps[/bold magenta]",
        )


def _fmt_latency(ms: float | None) -> Text:
    if ms is None:
        return Text("—", style="dim")
    style = "green" if ms < 40 else "yellow" if ms < 100 else "red"
    return Text(f"{ms:.1f}", style=style)


def _fmt_loss(pct: float | None) -> Text:
    if pct is None:
        return Text("—", style="dim")
    if pct <= 0:
        return Text("0%", style="dim")
    return Text(f"{pct:.0f}%", style="bold red")


_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def results_table(report: PipelineReport, limit: int) -> Table:
    show_bw = report.bandwidth_tested > 0
    table = Table(box=box.SIMPLE_HEAD, header_style="bold cyan", pad_edge=False)
    table.add_column("#", justify="right", style="bold")
    table.add_column("Relay", style="bold", no_wrap=True)
    table.add_column("Location", max_width=24)
    table.add_column("Provider", style="dim", max_width=14)
    table.add_column("Gbps", justify="right", style="dim")
    table.add_column("Latency", justify="right")
    table.add_column("Jitter", justify="right")
    table.add_column("Loss", justify="right")
    if show_bw:
        table.add_column("Mbps ↓", justify="right", style="bold magenta")
    table.add_column("Eff. ms", justify="right")

    for rr in report.results[:limit]:
        if not rr.alive:
            continue
        probe = rr.best_probe
        rank = f"{rr.rank} {_MEDALS.get(rr.rank, '')}".strip() if rr.rank else "—"
        row = [
            rank,
            rr.relay.hostname,
            rr.relay.location,
            rr.relay.provider + (" ◆" if rr.relay.owned else ""),
            str(rr.relay.network_port_speed or "?"),
            _fmt_latency(probe.rtt_avg if probe else None),
            Text(f"{probe.jitter:.1f}", style="dim") if probe else Text("—"),
            _fmt_loss(probe.loss_pct if probe else None),
        ]
        if show_bw:
            if rr.bandwidth and rr.bandwidth.error is None:
                if rr.bandwidth.fast_failed:
                    row.append(f"{rr.bandwidth.mbps:.0f} ⚡")
                else:
                    row.append(f"{rr.bandwidth.mbps:.0f}")
            elif rr.bandwidth:
                row.append(Text("err", style="red"))
            else:
                row.append(Text("—", style="dim"))
        row.append(_fmt_latency(rr.effective_ms))
        table.add_row(*row)
    return table


def render_report(report: PipelineReport, limit: int) -> None:
    console.print()
    console.print(results_table(report, limit))
    best = report.best
    if best is None:
        console.print("[bold red]No reachable relays.[/bold red]")
        return
    probe = best.best_probe
    lines = [
        f"[bold green]{best.relay.hostname}[/bold green]  "
        f"[dim]{best.relay.location} · {best.relay.provider}[/dim]",
        f"latency [bold]{probe.rtt_avg:.1f} ms[/bold]"
        f" · jitter {probe.jitter:.1f} ms · loss {probe.loss_pct:.0f}%",
    ]
    if best.bandwidth and best.bandwidth.error is None:
        lines[-1] += f" · [bold magenta]{best.bandwidth.mbps:.0f} Mbps ↓[/bold magenta]"
    if report.applied:
        lines.append("[green]✓ applied — you are connected to this relay[/green]")
    else:
        lines.append(f"[dim]apply with:[/dim] mvopt apply  [dim]or[/dim]  "
                     f"mullvad relay set location {best.relay.hostname}")
    console.print(Panel("\n".join(lines), title="[bold]Best relay[/bold]",
                        border_style="green", expand=False))
    for note in report.notes:
        console.print(f"[dim]• {note}[/dim]")


def relays_table(relays: list[Relay]) -> Table:
    table = Table(box=box.SIMPLE_HEAD, header_style="bold cyan", pad_edge=False)
    table.add_column("Relay", style="bold")
    table.add_column("Location")
    table.add_column("Provider")
    table.add_column("Gbps", justify="right")
    table.add_column("Owned", justify="center")
    table.add_column("DAITA", justify="center")
    table.add_column("Active", justify="center")
    for r in relays:
        table.add_row(
            r.hostname,
            r.location,
            r.provider,
            str(r.network_port_speed or "?"),
            "✓" if r.owned else "",
            "✓" if r.daita else "",
            Text("✓", style="green") if r.active else Text("✗", style="red"),
        )
    return table


def render_doctor(checks: list[dict]) -> None:
    table = Table(box=box.SIMPLE_HEAD, header_style="bold cyan", show_lines=False)
    table.add_column("Check", style="bold")
    table.add_column("Status", justify="center")
    table.add_column("Detail", style="dim")
    for c in checks:
        status = Text("✓ ok", style="green") if c["ok"] else Text("✗ fail", style="bold red")
        table.add_row(c["name"], status, c["detail"])
    console.print(table)

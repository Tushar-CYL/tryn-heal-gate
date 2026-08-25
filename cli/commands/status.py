"""tryn status — docker-compose ps + HTTP health probes.

Spec §13.4 / §21.2. The output is a table with one row per operator-
facing service plus the three HTTP endpoints.
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from cli.utils import docker as docker_utils
from cli.utils import health as health_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="status", help="Show service + endpoint health.")
    def status(
        json_output: bool = typer.Option(False, "--json", help="Emit JSON instead of a table."),
    ) -> None:
        # Read-only command: don't abort if the daemon is wedged, just warn
        # and show best-effort output (HTTP probes may still work).
        ok, detail = docker_utils.daemon_ok()
        if not ok:
            console.print(
                f"[yellow]Docker daemon not responding ({detail}). "
                "Showing best-effort status — restart Docker manually if this persists "
                "(see docs/docker-reliability.md).[/yellow]"
            )
        if json_output:
            _print_json()
            return
        _print_table()


def _print_table() -> None:
    # Container rows
    table = Table(title="Tryn-Observed — container status", show_lines=False)
    table.add_column("Service", style="cyan")
    table.add_column("Container", style="dim")
    table.add_column("State", style="bold")
    for svc, container in docker_utils.CONTAINER_NAMES.items():
        if svc == "nginx":
            continue
        state = docker_utils.state_of(svc)
        health = docker_utils.health_of(svc)
        style = "green" if health in ("healthy", "running") else "red"
        table.add_row(svc, container, f"[{style}]{health}[/{style}]")
    console.print(table)

    # HTTP rows
    http_table = Table(title="HTTP endpoints", show_lines=False)
    http_table.add_column("URL", style="cyan")
    http_table.add_column("Status", style="bold")
    for row in health_utils.all_health():
        url = row["url"]
        status = row["status"]
        ok = bool(row["http_ok"])
        style = "green" if ok else "red"
        http_table.add_row(url, f"[{style}]{status}[/{style}]")
    console.print(http_table)


def _print_json() -> None:
    import json
    out = {
        "containers": {
            svc: {
                "container": docker_utils.container_of(svc),
                "state": docker_utils.state_of(svc),
                "health": docker_utils.health_of(svc),
            }
            for svc in docker_utils.CONTAINER_NAMES
            if svc != "nginx"
        },
        "http": health_utils.all_health(),
    }
    console.print(json.dumps(out, indent=2))

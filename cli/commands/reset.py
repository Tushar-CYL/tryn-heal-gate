"""tryn reset — full wipe of the Tryn stack and its volumes.

Spec §13.4 / §21.2. Requires the user to type ``RESET`` to confirm.
This is destructive and irreversible — the audit log, fix memory,
Keycloak user store, and all observability data are deleted.
"""

from __future__ import annotations

import typer
from rich.console import Console

from cli.utils import docker as docker_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="reset", help="DESTRUCTIVE — tear down the stack AND remove every named volume.")
    def reset(
        yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt (dangerous)."),
    ) -> None:
        docker_utils.require_daemon(console)
        console.print(
            "[bold red]This will permanently delete:[/bold red]\n"
            "  - All audit log rows in Postgres\n"
            "  - All fix memory in Qdrant\n"
            "  - All healing records\n"
            "  - All Keycloak users + realm config\n"
            "  - All Grafana dashboards + data sources\n"
            "  - All Kibana index patterns + saved searches\n"
            "  - All Vault secrets\n"
            "  - All Redpanda topics + their offsets",
        )
        if not yes:
            console.print("\n[bold]Type RESET to confirm:[/bold]")
            typed = typer.prompt("", default="", show_default=False)
            if typed.strip() != "RESET":
                console.print("[green]Aborted — no changes made.[/green]")
                raise typer.Abort()

        console.print("[dim]Tearing down the stack and removing volumes...[/dim]")
        res = docker_utils.run_compose("down", "--volumes", "--remove-orphans", check=False, capture=True)
        if res.returncode != 0:
            console.print(f"[red]docker compose down --volumes failed (exit {res.returncode})[/red]")
            if res.stderr:
                console.print(res.stderr[:1500])
            raise typer.Exit(code=1)
        console.print("[green]Stack torn down. All data volumes removed.[/green]")
        console.print("Run [bold]tryn install && tryn start[/bold] to bring the stack back.")
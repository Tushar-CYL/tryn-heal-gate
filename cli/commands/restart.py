"""tryn restart — rolling restart with no data loss.

Spec §13.4. ``docker compose restart`` restarts the running containers in
place: it does NOT recreate them or touch named volumes, so all data
(Postgres, Qdrant, ES indices, Vault, Redpanda topics) is preserved. An
optional service argument restarts a single service, which is what
``tryn resetpassword``'s "restart grafana" hint refers to.
"""

from __future__ import annotations

import typer
from rich.console import Console

from cli.utils import docker as docker_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="restart", help="Rolling restart of the stack (or a single service). No data loss.")
    def restart(
        services: list[str] = typer.Argument(
            None, help="Optional service name(s) to restart — e.g. tryn-gate, grafana. Omit for all."
        ),
        wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait for services to become healthy."),
        timeout: int = typer.Option(300, help="Seconds to wait for services to be healthy."),
    ) -> None:
        # Never restart the Docker daemon itself — only service containers.
        docker_utils.require_daemon(console)

        target = services or []
        label = ", ".join(target) if target else "all services"
        console.print(f"[dim]Rolling restart of {label}…[/dim]")

        res = docker_utils.run_compose("restart", *target, check=False, capture=True)
        if res.returncode != 0:
            console.print(f"[red]docker compose restart failed (exit {res.returncode})[/red]")
            if res.stderr:
                console.print(res.stderr[:1500])
            raise typer.Exit(code=1)

        if wait:
            console.print("[dim]Waiting for services to be healthy…[/dim]")
            if docker_utils.wait_until_healthy(timeout=timeout):
                console.print("[green]Restart complete. All services healthy.[/green]")
            else:
                console.print(
                    f"[yellow]Restart issued but services did not all become healthy in {timeout}s — "
                    "check `tryn status`.[/yellow]"
                )
                raise typer.Exit(code=2)
        else:
            console.print("[green]Restart issued.[/green]")

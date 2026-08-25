"""tryn stop — docker compose down. Keeps volumes by default."""

from __future__ import annotations

import typer
from rich.console import Console

from cli.utils import docker as docker_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="stop", help="Stop the Tryn stack (keeps volumes by default).")
    def stop(
        volumes: bool = typer.Option(False, "--volumes", "-v", help="Also remove named volumes (full reset)."),
    ) -> None:
        docker_utils.require_daemon(console)
        args = ["down"]
        if volumes:
            args.append("--volumes")
        result = docker_utils.run_compose(*args, check=False, capture=True)
        if result.returncode != 0:
            console.print(f"[red]docker compose down failed (exit {result.returncode})[/red]")
            if result.stderr:
                console.print(result.stderr[:1500])
            raise typer.Exit(code=1)
        if volumes:
            console.print("[green]Stack stopped. Volumes removed.[/green]")
        else:
            console.print("[green]Stack stopped. Volumes preserved.[/green]")

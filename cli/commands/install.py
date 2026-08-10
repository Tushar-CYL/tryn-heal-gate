"""tryn install — bootstrap the CLI + verify dependencies.

Spec §13.4 / §21.2. Steps:
  1. Check that ``docker`` and ``docker compose`` are present.
  2. Copy ``.env.example`` to ``.env`` if no ``.env`` exists.
  3. Run ``docker compose -f infra/docker-compose.yml pull`` to fetch
     the published images (no-op fallback if the user is building
     from source).
  4. Print a summary of what to do next (``tryn start``).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel

from cli.utils import docker as docker_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="install", help="Bootstrap the Tryn CLI: check docker, write .env, pull images.")
    def install(
        offline: bool = typer.Option(False, "--offline", help="Pull the offline-mode image set instead."),
        skip_pull: bool = typer.Option(False, "--skip-pull", help="Skip the `docker compose pull` step."),
    ) -> None:
        # 1. docker preflight
        if not shutil.which("docker"):
            console.print("[red]docker not found in PATH[/red]")
            raise typer.Exit(code=1)
        if not shutil.which("docker") or _compose_works():
            pass
        else:
            console.print("[red]docker compose v2 not available[/red]")
            raise typer.Exit(code=1)

        # 2. .env bootstrap
        repo = docker_utils.repo_root()
        env_file = repo / ".env"
        example = repo / ".env.example"
        if not env_file.exists() and example.exists():
            shutil.copy2(example, env_file)
            console.print(f"[green]Wrote {env_file}[/green] from .env.example")
        elif env_file.exists():
            console.print(f"[dim]{env_file} already present — left untouched[/dim]")
        else:
            console.print("[yellow]No .env or .env.example found — continuing with compose defaults[/yellow]")

        # 3. pull images (best-effort; not fatal on offline)
        if not skip_pull:
            console.print("[dim]Pulling images (this can take a few minutes on first run)...[/dim]")
            result = docker_utils.run_compose("pull", offline=offline, check=False, capture=True)
            if result.returncode != 0:
                console.print(f"[yellow]docker compose pull failed (exit {result.returncode}); you can build locally instead[/yellow]")
                if result.stderr:
                    console.print(result.stderr[:500])

        console.print(
            Panel.fit(
                "[green]Install complete.[/green]\n\n"
                "Next step:\n"
                "  [bold]tryn start[/bold]   bring up the full stack\n"
                "  [bold]tryn status[/bold]  check that every service is healthy",
                title="tryn install",
            )
        )


def _compose_works() -> bool:
    """Return True if ``docker compose version`` exits 0."""
    import subprocess
    try:
        subprocess.run(["docker", "compose", "version"], capture_output=True, check=True, timeout=5)
        return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return False

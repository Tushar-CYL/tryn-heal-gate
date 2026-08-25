"""tryn update — refresh source + rebuild images.

Spec §13.4. Steps:
  1. ``git pull`` (if the repo is a git checkout).
  2. ``docker compose -f infra/docker-compose.yml build --pull`` so each
     image is rebuilt with the latest base layers.
  3. ``docker compose up -d`` to restart with the new images.
  4. Wait for services to come back healthy.
  5. (Phase 8 / R4) Run ``scripts/rotate-vault-secrets.sh`` so AppRole
     secret-ids rotate after the rebuild — fresh images + new code
     should ship with fresh credentials.
"""

from __future__ import annotations

import shutil
import subprocess
import typer
from rich.console import Console

from cli.utils import docker as docker_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="update", help="Pull latest source, rebuild images, restart the stack.")
    def update(
        skip_pull: bool = typer.Option(False, "--skip-pull", help="Skip `git pull` (use when not in a git checkout)."),
        skip_rebuild: bool = typer.Option(False, "--skip-rebuild", help="Skip `docker compose build`."),
    ) -> None:
        docker_utils.require_daemon(console)
        if not skip_pull:
            if shutil.which("git"):
                # Only pull if the repo is a git checkout.
                if (docker_utils.repo_root() / ".git").exists():
                    console.print("[dim]git pull...[/dim]")
                    res = subprocess.run(
                        ["git", "pull"],
                        cwd=docker_utils.repo_root(),
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    if res.returncode != 0:
                        console.print(f"[yellow]git pull failed (exit {res.returncode}); continuing[/yellow]")
                        if res.stderr:
                            console.print(res.stderr[:500])
                else:
                    console.print("[dim]No .git directory — skipping git pull[/dim]")
            else:
                console.print("[dim]git not installed — skipping git pull[/dim]")

        if not skip_rebuild:
            console.print("[dim]Rebuilding images...[/dim]")
            res = docker_utils.run_compose("build", "--pull", check=False, capture=True)
            if res.returncode != 0:
                console.print(f"[red]docker compose build failed (exit {res.returncode})[/red]")
                if res.stderr:
                    console.print(res.stderr[:1500])
                raise typer.Exit(code=1)

        console.print("[dim]Restarting stack...[/dim]")
        res = docker_utils.run_compose("up", "-d", check=False, capture=True)
        if res.returncode != 0:
            console.print(f"[red]docker compose up failed (exit {res.returncode})[/red]")
            if res.stderr:
                console.print(res.stderr[:1500])
            raise typer.Exit(code=1)

        if docker_utils.wait_until_healthy(timeout=300):
            console.print("[green]Update complete. All services healthy.[/green]")
        else:
            console.print("[yellow]Update complete but services did not all become healthy in 300s.[/yellow]")
            raise typer.Exit(code=2)

        # Phase 8 / R4 — rotate Vault AppRole secrets after the update so
        # the new code ships with fresh credentials. The rotation script
        # is non-blocking on failure: a failed rotation prints a warning
        # but does not abort the update.
        rotate_script = docker_utils.repo_root() / "scripts" / "rotate-vault-secrets.sh"
        if rotate_script.exists():
            console.print("[dim]Rotating Vault AppRole secrets...[/dim]")
            res = subprocess.run(
                ["bash", str(rotate_script)],
                cwd=docker_utils.repo_root(),
                check=False,
                capture_output=True,
                text=True,
            )
            if res.returncode == 0:
                console.print("[green]Vault secret rotation: ok[/green]")
            else:
                console.print(
                    f"[yellow]Vault secret rotation reported failures "
                    f"(exit {res.returncode}); see logs[/yellow]"
                )
                if res.stdout:
                    console.print(res.stdout[-500:])
                if res.stderr:
                    console.print(res.stderr[-500:])

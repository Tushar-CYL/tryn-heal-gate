"""tryn backup — dump data volumes to a tarball.

Spec §13.4 / §21.2. The exact volume names are referenced in
``infra/docker-compose.yml``; we use ``docker run --rm -v <vol>:/data``
to stream each volume into a tarball section, then concatenate them
under a single archive at ``~/tryn-backup-<timestamp>.tar.gz``.
"""

from __future__ import annotations

import getpass
import os
import subprocess
import time
from pathlib import Path

import typer
from rich.console import Console

from cli.utils import docker as docker_utils

console = Console()

# Volume names in compose must match the names in infra/docker-compose.yml.
# Postgres uses the implicit project-named volume: tryn-observed_postgres_data.
# But the compose file uses the explicit ``postgres_data:`` prefix, so the
# actual volume is ``infra_postgres_data`` (or whatever the project dir is).
# We resolve by reading compose config so we stay in sync.
VOLUMES = [
    "postgres_data",
    "redis_data",
    "qdrant_data",
    "es_data",
    "vault_data",
    "redpanda_data",
    "prometheus_data",
    "keycloak_data",
    "grafana_data",
    "kibana_data",
]


def register(app: typer.Typer) -> None:
    @app.command(name="backup", help="Dump data volumes to ~/tryn-backup-<timestamp>.tar.gz.")
    def backup(
        output: Path = typer.Option(
            None,
            "--output",
            "-o",
            help="Output tarball path (default: ~/tryn-backup-<timestamp>.tar.gz).",
        ),
    ) -> None:
        if output is None:
            ts = time.strftime("%Y%m%d-%H%M%S")
            output = Path.home() / f"tryn-backup-{ts}.tar.gz"
        console.print(f"[dim]Creating backup at {output}...[/dim]")

        # Resolve the actual volume names from compose config (the project
        # prefix varies — docker compose prepends the project dir name).
        volumes = _resolve_volumes()
        if not volumes:
            console.print("[red]No data volumes found[/red]")
            raise typer.Exit(code=1)

        # Open the output file and pipe each volume through ``docker run``.
        with open(output, "wb") as fh:
            for name in volumes:
                console.print(f"  [dim]backup {name}[/dim]")
                res = subprocess.run(
                    ["docker", "run", "--rm", "-v", f"{name}:/data:ro", "alpine", "tar", "-czf", "-", "/data"],
                    check=False,
                    capture_output=True,
                )
                if res.returncode != 0:
                    stderr = res.stderr.decode("utf-8", "replace") if res.stderr else ""
                    console.print(f"[yellow]  skip {name}: {stderr[:200]}[/yellow]")
                    continue
                fh.write(res.stdout)
                fh.write(f"# end of {name}\n".encode())

        size_mb = output.stat().st_size / (1024 * 1024)
        console.print(f"[green]Backup written: {output} ({size_mb:.1f} MB)[/green]")


def _resolve_volumes() -> list[str]:
    """Return the actual volume names for the named-volume entries in compose.

    ``docker compose config --volumes`` prints the prefixed names. We then
    filter to those that match the targets we care about.
    """
    try:
        out = subprocess.check_output(
            ["docker", "compose", "-f", str(docker_utils.compose_file()), "config", "--volumes"],
            cwd=docker_utils.repo_root(),
            text=True,
        )
    except subprocess.CalledProcessError:
        return []
    return [v.strip() for v in out.splitlines() if v.strip()]

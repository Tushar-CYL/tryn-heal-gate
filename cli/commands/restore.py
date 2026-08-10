"""tryn restore — load a backup tarball back into the data volumes.

Spec §13.4 / §21.2. The mirror of ``tryn backup`` — extracts the archive
into each named volume using ``docker run --rm -v <vol>:/data``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import typer
from rich.console import Console

from cli.utils import docker as docker_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="restore", help="Restore data volumes from a backup tarball.")
    def restore(
        archive: Path = typer.Argument(..., help="Path to the backup tarball created by `tryn backup`."),
        yes: bool = typer.Option(False, "--yes", "-y", help="Skip the destructive confirmation prompt."),
    ) -> None:
        if not archive.exists():
            console.print(f"[red]Backup file not found: {archive}[/red]")
            raise typer.Exit(code=1)
        if not yes:
            console.print(
                "[bold red]This will overwrite the data volumes.[/bold red]\n"
                f"Restore from [bold]{archive}[/bold] into the running stack?",
            )
            if not typer.confirm("Continue?", default=False):
                raise typer.Abort()

        # Stop the stack first so volumes aren't being written while we
        # restore them.
        console.print("[dim]Stopping stack...[/dim]")
        docker_utils.run_compose("down", check=False, capture=True)

        # Extract sections delimited by the ``# end of <name>`` markers
        # ``tryn backup`` writes.
        volumes = _resolve_volumes()
        try:
            with open(archive, "rb") as fh:
                for name in volumes:
                    console.print(f"  [dim]restore {name}[/dim]")
                    data = _read_section(fh, name)
                    if data is None:
                        console.print(f"  [yellow]no section for {name} — skipping[/yellow]")
                        continue
                    # Pipe the tarball into a temporary container that has
                    # the target volume mounted.
                    res = subprocess.run(
                        ["docker", "run", "--rm", "-i", "-v", f"{name}:/data", "alpine", "tar", "-xzf", "-", "-C", "/data"],
                        input=data,
                        check=False,
                        capture_output=True,
                    )
                    if res.returncode != 0:
                        stderr = res.stderr.decode("utf-8", "replace") if res.stderr else ""
                        console.print(f"[red]  restore {name} failed: {stderr[:200]}[/red]")
        finally:
            console.print("[dim]Restarting stack...[/dim]")
            docker_utils.run_compose("up", "-d", check=False, capture=True)
        console.print(f"[green]Restore from {archive} complete.[/green]")


def _resolve_volumes() -> list[str]:
    try:
        out = subprocess.check_output(
            ["docker", "compose", "-f", str(docker_utils.compose_file()), "config", "--volumes"],
            cwd=docker_utils.repo_root(),
            text=True,
        )
    except subprocess.CalledProcessError:
        return []
    return [v.strip() for v in out.splitlines() if v.strip()]


def _read_section(fh, name: str) -> bytes | None:
    """Read from ``fh`` until the ``# end of <name>`` marker."""
    buf = bytearray()
    while True:
        chunk = fh.readline()
        if not chunk:
            return None
        try:
            text = chunk.decode("utf-8", "replace")
        except Exception:
            buf.extend(chunk)
            continue
        if text.strip() == f"# end of {name}":
            return bytes(buf)
        buf.extend(chunk)
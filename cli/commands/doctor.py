"""tryn doctor — one-command install/health diagnosis.

The install stack is large (15 services). When a fresh client install fails it
usually fails for one of a handful of concrete, fixable reasons: the Docker
daemon is down, a host port is already taken, the machine is under-resourced,
the compose file can't interpolate a missing ``.env`` value, or the disk is
nearly full. ``tryn doctor`` checks every one of those in a single pass and
prints an actionable diagnosis instead of leaving the operator to decode a
``docker compose up`` stack trace.

It is read-only and safe to run at any time — before installing, after a
failed ``tryn start``, or as a periodic health probe. Exit codes:

    0  everything green
    1  one or more BLOCKING problems (install/start will fail until fixed)
    2  only non-blocking warnings (install can proceed, but read them)
"""

from __future__ import annotations

import shutil

import typer
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table

from cli.utils import docker as docker_utils
from cli.utils import preflight

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="doctor", help="Diagnose install/runtime problems and print how to fix them.")
    def doctor() -> None:
        console.print(Rule("[bold]Tryn-Observed — doctor[/bold]"))

        blocking: list[str] = []
        warnings: list[str] = []

        # 1. Docker daemon — the single most common install blocker.
        ok, detail = docker_utils.daemon_ok()
        _row("Docker daemon", ok, detail if ok else f"not responding — {detail}")
        if not ok:
            blocking.append(
                "Docker daemon is not responding. `tryn install` / `tryn start` will try "
                "to start Docker Desktop for you automatically (Windows/macOS); or start it "
                "yourself — `sudo systemctl start docker` on Linux — then re-run `tryn doctor`."
            )

        # 2. System requirements + host-port conflicts (preflight).
        console.print()
        for r in preflight.run_all():
            _row(r.name, r.ok, r.detail)
            if r.ok:
                continue
            if r.fatal:
                blocking.append(f"{r.name}: {r.detail}")
            elif r.name.startswith("Port "):
                warnings.append(
                    f"{r.name} is in use ({r.detail}). Either free it or override the "
                    "matching *_PORT in .env before `tryn start`."
                )
            elif r.name == "RAM":
                warnings.append(
                    f"RAM is below the recommended 8 GB ({r.detail}). `tryn start` will "
                    "auto-enable the low-RAM profile (--lite) so the stack fits; for "
                    "offline/Ollama on this host, use a small model and raise Docker "
                    "Desktop memory to ≥ 6 GB."
                )
            else:
                warnings.append(f"{r.name}: {r.detail}")

        # 3. .env present (compose interpolates several required values from it).
        console.print()
        repo = docker_utils.repo_root()
        env_present = (repo / ".env").exists()
        _row(".env file", env_present, "present" if env_present else "missing — using compose defaults")
        if not env_present:
            warnings.append(
                "No .env file. `tryn install` copies .env.example → .env; production "
                "installs must fill in the [REQUIRED] secrets before `tryn start`."
            )

        # 4. Compose file parses + interpolates cleanly (catches typos and
        #    unset ${VARS} before they blow up mid `up`). Only meaningful if
        #    the daemon is up — `docker compose config` doesn't need it, but
        #    the plugin does need to exist.
        compose_ok, compose_detail = _validate_compose()
        _row("Compose config", compose_ok, compose_detail)
        if not compose_ok:
            blocking.append(f"docker compose config is invalid: {compose_detail}")

        # ---- verdict --------------------------------------------------------
        console.print()
        if blocking:
            _print_issues("Blocking problems (fix before installing)", blocking, "red")
        if warnings:
            _print_issues("Warnings (install can proceed)", warnings, "yellow")

        if blocking:
            console.print(Panel.fit("[red bold]Not ready.[/red bold] Fix the blocking problems above, then re-run `tryn doctor`.", border_style="red"))
            raise typer.Exit(code=1)
        if warnings:
            console.print(Panel.fit("[yellow bold]Ready with warnings.[/yellow bold] Review the warnings, then run `tryn install` / `tryn start`.", border_style="yellow"))
            raise typer.Exit(code=2)
        console.print(Panel.fit("[green bold]All checks passed.[/green bold] Run `tryn install` then `tryn start`.", border_style="green"))


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _row(name: str, ok: bool, detail: str) -> None:
    from rich.markup import escape

    mark = "[green]✓[/green]" if ok else "[red]✗[/red]"
    style = "dim" if ok else "red"
    console.print(f"  {mark} {name:<18} [{style}]{escape(detail)}[/{style}]")


def _print_issues(title: str, items: list[str], color: str) -> None:
    from rich.markup import escape

    table = Table(title=f"[{color}]{title}[/{color}]", show_header=False, show_lines=False, expand=True)
    table.add_column("#", style=color, width=3)
    table.add_column("Fix", style="bold")
    for i, item in enumerate(items, 1):
        table.add_row(str(i), escape(item))
    console.print(table)


def _validate_compose() -> tuple[bool, str]:
    """Return (ok, detail) from `docker compose config -q`.

    A non-zero exit means the compose file (plus .env interpolation) is
    broken — the exact class of error that otherwise only surfaces halfway
    through `docker compose up`.
    """
    if not shutil.which("docker"):
        return False, "docker CLI not found on PATH"
    try:
        result = docker_utils.run_compose("config", "-q", check=False, capture=True)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)[:200]
    if result.returncode == 0:
        return True, "valid"
    detail = (result.stderr or result.stdout or "invalid").strip().splitlines()
    return False, (detail[-1] if detail else "invalid")[:200]

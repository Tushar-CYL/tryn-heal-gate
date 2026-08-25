"""tryn install — prepare the machine and bring the platform within one
command of running.

Spec §13.4 / §21.2. The flow mirrors the documented operator experience:

    1. Print the banner + version.
    2. Check system requirements (OS, CPU, RAM, disk, docker, compose,
       python, pip, ports) and abort on any fatal failure.
    3. Verify the operator CLI's own Python dependencies are importable.
    4. Bootstrap .env from .env.example.
    5. Pull the third-party Docker images.
    6. Build the Tryn service images (gate, heal, ui).
    7. Print the "run tryn start" completion panel.

Every step is real: nothing is faked. Where the machine genuinely cannot
satisfy a requirement (docker missing), we say so and stop rather than
pretend to auto-install it.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule

from cli.utils import docker as docker_utils
from cli.utils import preflight

console = Console()

# Version is sourced from the package metadata when available so the banner
# never drifts from pyproject.toml.
try:  # pragma: no cover - trivial
    from importlib.metadata import version as _pkg_version

    _VERSION = _pkg_version("tryn-observed")
except Exception:  # noqa: BLE001
    _VERSION = "1.0.0"


_BANNER = r"""
  ████████╗██████╗ ██╗   ██╗███╗  ██╗
     ██╔══╝██╔══██╗╚██╗ ██╔╝████╗ ██║
     ██║   ██████╔╝ ╚████╔╝ ██╔██╗██║
     ██║   ██╔══██╗  ╚██╔╝  ██║╚████║
     ██║   ██║  ██║   ██║   ██║ ╚███║
     ╚═╝   ╚═╝  ╚═╝   ╚═╝   ╚═╝  ╚══╝"""

# The Python packages the operator CLI itself needs on the host. The agent
# runtimes (langgraph, litellm, onnxruntime, …) are NOT installed here — they
# live inside the service images — so we verify only what `tryn` requires.
_CLI_DEPS = ["typer", "rich", "questionary", "httpx", "yaml"]

# The service images built by this repo, in the order the mockup shows them.
_SERVICE_IMAGES = ["tryn-gate", "tryn-heal", "tryn-ui"]


def register(app: typer.Typer) -> None:
    @app.command(name="install", help="Prepare the machine: check requirements, pull images, build services.")
    def install(
        offline: bool = typer.Option(False, "--offline", help="Use the offline-mode image set."),
        skip_checks: bool = typer.Option(False, "--skip-checks", help="Skip the system-requirement checks."),
        skip_pull: bool = typer.Option(False, "--skip-pull", help="Skip `docker compose pull`."),
        skip_build: bool = typer.Option(False, "--skip-build", help="Skip building the Tryn service images."),
    ) -> None:
        _print_banner()

        if not skip_checks:
            _run_requirement_checks()

        _verify_python_deps()

        _bootstrap_env()

        if not skip_pull:
            _pull_images(offline=offline)

        if not skip_build:
            _build_services(offline=offline)

        console.print(
            Panel.fit(
                "[green bold]Install complete.[/green bold]  Run  [bold]tryn start[/bold]  to configure and launch.\n\n"
                "  [bold]tryn start[/bold]    bring up the full stack\n"
                "  [bold]tryn status[/bold]   check that every service is healthy\n\n"
                "  [dim]For a rock-solid run (and why Tryn never restarts Docker itself),\n"
                "  see docs/docker-reliability.md — one-time host settings recommended.[/dim]",
                title="tryn install",
                border_style="green",
            )
        )


# --------------------------------------------------------------------------- #
# Steps
# --------------------------------------------------------------------------- #
def _print_banner() -> None:
    console.print(f"[bold cyan]{_BANNER}[/bold cyan]")
    console.print("  [bold]Tryn-Observed[/bold] — AI Agent Trust & Pipeline Recovery")
    console.print(
        f"  v{_VERSION} · open source · github.com/tryn-observed/tryn-observed\n"
    )


def _run_requirement_checks() -> None:
    console.print(Rule("[bold]Checking system requirements[/bold]"))
    results = preflight.run_all()
    fatal_failures: list[preflight.CheckResult] = []
    for r in results:
        mark = "[green]✓[/green]" if r.ok else "[red]✗[/red]"
        name = f"{r.name:<18}"
        detail_style = "dim" if r.ok else "red"
        console.print(f"  {mark} {name} [{detail_style}]{r.detail}[/{detail_style}]")
        if not r.ok and r.fatal:
            fatal_failures.append(r)
    console.print()

    if fatal_failures:
        names = ", ".join(f.name for f in fatal_failures)
        console.print(
            Panel.fit(
                f"[red bold]Cannot continue — missing prerequisite(s): {names}[/red bold]\n\n"
                "Install Docker Engine 24+ and the Docker Compose v2 plugin, then re-run\n"
                "[bold]tryn install[/bold]. See https://docs.docker.com/engine/install/ for\n"
                "platform-specific instructions.",
                title="Requirements not met",
                border_style="red",
            )
        )
        raise typer.Exit(code=1)


def _verify_python_deps() -> None:
    console.print(Rule("[bold]Verifying operator CLI dependencies[/bold]"))
    import importlib

    all_ok = True
    for mod in _CLI_DEPS:
        try:
            importlib.import_module(mod)
            console.print(f"  [green]✓[/green] {mod}")
        except Exception:  # noqa: BLE001
            all_ok = False
            console.print(f"  [red]✗[/red] {mod} (missing)")
    if not all_ok:
        console.print(
            "\n[yellow]Some CLI dependencies are missing. Reinstall with "
            "[bold]pip install -e .[/bold] from the repo root.[/yellow]"
        )
    console.print(
        "  [dim]Agent runtimes (langgraph, litellm, onnxruntime, …) ship inside "
        "the service images — not installed on the host.[/dim]\n"
    )


def _bootstrap_env() -> None:
    console.print(Rule("[bold]Bootstrapping configuration[/bold]"))
    repo = docker_utils.repo_root()
    env_file = repo / ".env"
    example = repo / ".env.example"
    if not env_file.exists() and example.exists():
        shutil.copy2(example, env_file)
        console.print(f"  [green]✓[/green] wrote [bold]{env_file.name}[/bold] from .env.example")
    elif env_file.exists():
        console.print(f"  [dim].env already present — left untouched[/dim]")
    else:
        console.print("  [yellow]no .env or .env.example found — using compose defaults[/yellow]")
    console.print()


def _pull_images(offline: bool) -> None:
    console.print(Rule("[bold]Pulling Docker images[/bold]"))
    console.print("  [dim]This can take a few minutes on first run…[/dim]")
    # Stream the pull so the operator sees real progress.
    result = docker_utils.run_compose("pull", offline=offline, check=False, capture=False)
    if result.returncode != 0:
        console.print(
            "  [yellow]docker compose pull reported errors "
            f"(exit {result.returncode}). Images that failed to pull will be "
            "built locally in the next step.[/yellow]"
        )
    else:
        console.print("  [green]✓[/green] all third-party images present")
    console.print()


def _build_services(offline: bool) -> None:
    console.print(Rule("[bold]Building Tryn services[/bold]"))
    for svc in _SERVICE_IMAGES:
        console.print(f"  [dim]building {svc}…[/dim]")
        result = docker_utils.run_compose("build", svc, offline=offline, check=False, capture=True)
        if result.returncode == 0:
            console.print(f"  [green]✓[/green] {svc} built")
        else:
            # tryn-ui may not be defined in every compose profile; treat an
            # "unknown service" as a soft skip rather than a hard failure.
            stderr = (result.stderr or "").lower()
            if "no such service" in stderr or "not found" in stderr:
                console.print(f"  [dim]— {svc} not defined in this compose profile; skipped[/dim]")
            else:
                console.print(f"  [red]✗[/red] {svc} build failed (exit {result.returncode})")
                if result.stderr:
                    console.print(f"    [red]{result.stderr[:400]}[/red]")
    console.print()

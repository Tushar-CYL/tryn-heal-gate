"""tryn start — configure (first run) and launch the full stack.

Spec §13.4 / §21.2. On the first run this drops into the interactive setup
wizard (admin identity, LLM provider + live connection test, notifications,
deployment mode), persists everything to ``~/.tryn/config.yml`` + ``.env``,
then brings the stack up. On subsequent runs the wizard is skipped and the
saved config is reused. Steps:

  1. Run the wizard if ``~/.tryn/config.yml`` is absent (or --reconfigure).
  2. Warn / abort on dev placeholder TLS certs (Phase 8 / R6).
  3. ``docker compose up -d`` (+ offline overlay if configured/flagged).
  4. Wait for services to pass health.
  5. Print the platform URL panel, one-time credentials, and next steps.
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table

from cli.commands import wizard
from cli.utils import docker as docker_utils
from cli.utils import health as health_utils
from cli.utils import tryn_config as cfg

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="start", help="Configure (first run) and launch the Tryn stack.")
    def start(
        offline: bool = typer.Option(False, "--offline", help="Force the offline compose override (Ollama)."),
        lite: bool = typer.Option(None, "--lite/--no-lite", help="Low-RAM profile (trims memory). Auto-enabled on hosts with < 8 GB RAM."),
        reconfigure: bool = typer.Option(False, "--reconfigure", help="Re-run the setup wizard before starting."),
        wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait for services to become healthy."),
        timeout: int = typer.Option(300, help="Seconds to wait for services to be healthy."),
    ) -> None:
        # 0. Fail fast (with guidance) if the Docker daemon is wedged —
        #    Tryn never restarts Docker itself, only service containers.
        docker_utils.require_daemon(console)

        # 1. Configure on first run (or when asked).
        config = cfg.load_config()
        if reconfigure or not cfg.is_configured():
            config = wizard.run_wizard(reconfigure=reconfigure)

        # Offline mode is on if the flag is set OR the wizard chose it.
        offline = offline or config.get("llm", {}).get("mode") == "offline"

        # Low-RAM profile: honor an explicit --lite/--no-lite, otherwise
        # auto-enable on hosts with < 8 GB RAM so the stack fits instead of
        # OOM-killing services. Works with both online and offline modes.
        lite = _resolve_lite(lite)
        if lite:
            console.print("[cyan]Low-RAM profile enabled[/cyan] [dim](trimmed memory limits; --no-lite to disable).[/dim]")
            if offline:
                console.print(
                    "[yellow]Note:[/yellow] [dim]offline + low-RAM is tight — use a small model "
                    "(e.g. llama3.2:1b) and raise Docker Desktop memory to ≥ 6 GB.[/dim]"
                )

        # 2. Refuse to boot with dev placeholder certs on a networked host.
        _warn_on_dev_certs()

        # 3. Bring the stack up.
        console.print(Rule("[bold]Starting services[/bold]"))

        # 3a. Pull first, with retry + live progress. In offline mode this
        # fetches the large Ollama image; doing it here (instead of implicitly
        # inside `up`) means a transient download blip is retried and the
        # operator sees real progress rather than a silent, hung-looking `up`.
        console.print("[dim]Pulling any missing images (first run / offline mode can take a while)…[/dim]")
        if not docker_utils.pull_with_retry(offline=offline, lite=lite, console=console):
            console.print(
                "[yellow]Some images could not be pulled after retries. Continuing — "
                "`up` will report precisely which image is missing if it can't start.[/yellow]"
            )

        # 3b. Bring the stack up, streaming output so any failure (bad image,
        # port bind, OOM) is visible inline instead of truncated to 1500 chars.
        console.print("[dim]docker compose up -d …[/dim]")
        result = docker_utils.run_compose("up", "-d", offline=offline, lite=lite, check=False, capture=False)
        if result.returncode != 0:
            console.print(f"\n[red]docker compose up failed (exit {result.returncode}).[/red]")
            console.print("[dim]The failing step is in the output above.[/dim]")
            _dump_unhealthy_logs()
            console.print(
                "\n[dim]Diagnose with [bold]tryn doctor[/bold]  ·  "
                "full logs with [bold]tryn logs <service>[/bold][/dim]"
            )
            raise typer.Exit(code=1)

        # 4. Wait for health.
        if wait:
            console.print("[dim]Waiting for services to be healthy (Elasticsearch may take ~30s)…[/dim]")
            ok = docker_utils.wait_until_healthy(timeout=timeout)
            if not ok:
                console.print(f"[yellow]Timeout after {timeout}s — services below never became healthy.[/yellow]")
                _print_status_table()
                _dump_unhealthy_logs()
                console.print(
                    "\n[dim]Full logs: [bold]tryn logs <service>[/bold]  ·  "
                    "re-diagnose with [bold]tryn doctor[/bold][/dim]"
                )
                raise typer.Exit(code=2)

        _run_health_checks()

        # 5. Launch panel.
        _print_launch_panel(config)


# --------------------------------------------------------------------------- #
# Post-launch output
# --------------------------------------------------------------------------- #
def _print_status_table() -> None:
    table = Table(title="Tryn-Observed — service status", show_lines=False)
    table.add_column("Service", style="cyan")
    table.add_column("Container", style="dim")
    table.add_column("Health", style="bold")
    for svc, container in docker_utils.CONTAINER_NAMES.items():
        if svc == "nginx":
            continue
        h = docker_utils.health_of(svc)
        style = "green" if h in ("healthy", "running") else "red"
        table.add_row(svc, container, f"[{style}]{h}[/{style}]")
    console.print(table)


def _resolve_lite(flag: bool | None) -> bool:
    """Decide whether to apply the low-RAM profile.

    An explicit ``--lite`` / ``--no-lite`` always wins. When unspecified
    (``None``), auto-enable on hosts with less than the recommended 8 GB RAM so
    the full stack fits instead of OOM-killing services — the "fully automated"
    default. If RAM can't be probed, default to off (assume a capable host).
    """
    if flag is not None:
        return flag
    try:
        from cli.utils import preflight

        ram = preflight._total_ram_gb()
    except Exception:  # noqa: BLE001
        ram = None
    if ram is None:
        return False
    return ram + 0.5 < preflight.MIN_RAM_GB


def _dump_unhealthy_logs(tail: int = 40) -> None:
    """Print the tail of every service that isn't healthy/running.

    On a failed `tryn start` this is what turns an opaque "timeout" into an
    actionable error: the operator sees the real container log (bad password,
    port bind failure, OOM, missing cert) without having to know which of the
    15 services to inspect.
    """
    unhealthy = [
        svc for svc in docker_utils.CONTAINER_NAMES
        if svc != "nginx" and docker_utils.health_of(svc) not in ("healthy", "running")
    ]
    if not unhealthy:
        return
    console.print(Rule(f"[bold red]Logs for {len(unhealthy)} unhealthy service(s)[/bold red]"))
    for svc in unhealthy:
        state = docker_utils.health_of(svc)
        console.print(f"\n[bold]{svc}[/bold] [red]({state})[/red] — last {tail} lines:")
        out = docker_utils.run_compose("logs", "--tail", str(tail), svc, check=False, capture=True)
        text = (out.stdout or out.stderr or "").strip()
        if text:
            # Raw container logs contain '[...]' sequences (cert paths, arrays)
            # that Rich would parse as markup and crash on — print verbatim.
            console.print(text[-4000:], markup=False, highlight=False)
        else:
            console.print("[dim](no logs)[/dim]")


def _run_health_checks() -> None:
    console.print(Rule("[bold]Running health checks[/bold]"))
    for row in health_utils.all_health():
        ok = bool(row["http_ok"])
        mark = "[green]✓[/green]" if ok else "[red]✗[/red]"
        style = "green" if ok else "red"
        console.print(f"  {mark} {row['url']:<40} [{style}]{row['status']}[/{style}]")

    running = sum(
        1 for s in docker_utils.CONTAINER_NAMES
        if s != "nginx" and docker_utils.health_of(s) in ("healthy", "running")
    )
    total = len([s for s in docker_utils.CONTAINER_NAMES if s != "nginx"])
    style = "green" if running == total else "yellow"
    console.print(f"  [{style}]{running}/{total} services running[/{style}]\n")


def _print_launch_panel(config: dict) -> None:
    admin = config.get("admin", {})
    name = admin.get("name") or "operator"
    console.print(Panel.fit(
        f"[green bold]Tryn-Observed is running.[/green bold]  Welcome, {name}.",
        border_style="green",
    ))

    urls = Table(title="Your platform URLs", show_header=False, show_lines=False)
    urls.add_column("Service", style="cyan")
    urls.add_column("URL", style="bold")
    # Only URLs that are actually reachable from the host in the default
    # (prod-posture) compose. Internal services (postgres/redis/qdrant/
    # redpanda/vault/opa/keycloak) have no host ports — reach them through the
    # nginx ingress or `docker compose exec`. Grafana/Kibana serve HTTPS with a
    # self-signed dev cert, so your browser will warn on first visit.
    for label, url in [
        ("Ingress (nginx)", "http://localhost/  (redirects to Grafana)"),
        ("Gate API", "http://localhost:8000/docs"),
        ("Heal API", "http://localhost:8001/docs"),
        ("Grafana", "https://localhost:3000  (self-signed cert)"),
        ("Kibana", "https://localhost:5601  (self-signed cert)"),
        ("Prometheus", "http://localhost:9090"),
        ("Keycloak admin", "internal — via nginx or `tryn logs keycloak`"),
    ]:
        urls.add_row(label, url)
    console.print(urls)

    # One-time credentials — only if the creds file exists (first run).
    creds = cfg.creds_path()
    if creds.exists():
        admin_pw = cfg.current_secret("KEYCLOAK_ADMIN_PASSWORD") or "(see file)"
        console.print(Panel.fit(
            "[bold]Login credentials[/bold] (first run only — change after login)\n\n"
            f"  Email     {admin.get('email', '')}\n"
            f"  Password  {admin_pw}\n\n"
            f"[dim]Saved to {creds} · rotate later with `tryn resetpassword`[/dim]",
            border_style="yellow",
        ))

    llm = config.get("llm", {})
    console.print(Panel.fit(
        "[bold]What is running[/bold]\n\n"
        "  Tryn-Gate       watching for agent access requests → http://localhost:8000\n"
        "  Tryn-Heal       watching pipeline failures → Redpanda topic tryn.pipeline.failures\n"
        "  Causal fabric   Gate ↔ Heal signals active\n"
        "  OPA             policies loaded from infra/configs/opa/policies/\n"
        "  Vault           secrets engine ready\n"
        f"  LLM             {llm.get('provider', '?')} · {llm.get('model', '?')} ({llm.get('mode', '?')})\n"
        "  Embedding       BAAI/bge-m3 · ONNX · running locally",
        border_style="cyan",
    ))

    console.print(
        "[bold]Next steps[/bold]\n"
        "  1. Open the control plane → register your first agent\n"
        "  2. Read the quickstart → docs/quickstart.md\n"
        "  3. Connect an agent → docs/connect-agent.md\n"
        "  4. Set up your pipeline webhook → docs/pipeline-webhook.md\n\n"
        f"  Logs  [bold]{docker_utils.cli_invocation()} logs[/bold]   "
        f"Status [bold]{docker_utils.cli_invocation()} status[/bold]   "
        f"Diagnose [bold]{docker_utils.cli_invocation()} doctor[/bold]   "
        f"Restart [bold]{docker_utils.cli_invocation()} restart[/bold]   "
        f"Stop [bold]{docker_utils.cli_invocation()} stop[/bold]"
    )


# --------------------------------------------------------------------------- #
# Dev-cert guard (unchanged behaviour from the prior start.py)
# --------------------------------------------------------------------------- #
_DEV_ES_CERT_SHA256 = "7e5f2328fc7a2e4fadc7c2f8512c59ce0ffbfd9234b0e89a3075f6819e9b12a5"


def _has_dev_certs() -> bool:
    import hashlib
    from pathlib import Path

    repo = docker_utils.repo_root()
    es_cert = repo / "infra" / "configs" / "elasticsearch" / "certs" / "elasticsearch.crt"
    if not es_cert.exists():
        return False
    try:
        if hashlib.sha256(es_cert.read_bytes()).hexdigest() == _DEV_ES_CERT_SHA256:
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        text = es_cert.read_text(errors="ignore")
    except Exception:  # noqa: BLE001
        text = ""
    return "Tryn Internal CA" in text or "Tryn-Dev" in text


def _has_non_loopback_interface() -> bool:
    import socket

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
    except OSError:
        return False
    finally:
        s.close()
    return not (
        local_ip.startswith("127.")
        or local_ip.startswith("169.254.")
        or local_ip == "0.0.0.0"
    )


def _warn_on_dev_certs() -> None:
    if not _has_dev_certs():
        return
    console.print("\n[bold red]!!! DEV PLACEHOLDER TLS CERTIFICATES DETECTED !!![/bold red]")
    console.print(
        "[yellow]infra/configs/elasticsearch/certs/ still contains the\n"
        "self-signed placeholder certificates shipped with the repo.\n"
        "Before exposing Tryn-Observed to any network, replace them\n"
        "with real CA-signed certs:[/yellow]"
    )
    console.print(
        "    bash scripts/generate-certs.sh --self-signed tryn.internal\n"
        "    bash scripts/generate-certs.sh --letsencrypt tryn.example.com admin@example.com\n"
        "    bash scripts/generate-certs.sh --from-ca /etc/ssl/my-ca/\n"
    )
    if _has_non_loopback_interface():
        console.print(
            "[bold red]ABORTING: this host has a non-loopback network interface\n"
            "and the shipped-in-repo dev certs are still in place.[/bold red]"
        )
        console.print(
            "[bold red]Run scripts/generate-certs.sh above, then `tryn start` again.[/bold red]\n"
        )
        raise typer.Exit(code=3)
    console.print(
        "[yellow]Continuing startup with dev certs (loopback-only host is safe).[/yellow]\n"
    )

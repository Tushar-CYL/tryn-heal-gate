"""tryn start — bring up the full stack.

Spec §13.4 / §21.2. Steps:
  1. ``docker compose -f infra/docker-compose.yml up -d``
  2. If --offline, layer ``docker-compose.offline.yml`` on top.
  3. Wait for services to pass health. Print a final status table.
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from cli.utils import docker as docker_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="start", help="Bring up the Tryn stack (online or offline).")
    def start(
        offline: bool = typer.Option(False, "--offline", help="Use the offline compose override (Ollama)."),
        wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait for services to become healthy."),
        timeout: int = typer.Option(300, help="Seconds to wait for services to be healthy."),
    ) -> None:
        # Phase 8 / R6 — warn loudly if dev placeholder certs are still in
        # place. Production deploys must replace them with real CA-signed
        # certs via `bash scripts/generate-certs.sh --self-signed tryn.internal`
        # (or --letsencrypt / --from-ca) before exposing the stack to a
        # network. We don't block startup — the operator may genuinely
        # want to develop locally first — but the warning is unmissable.
        _warn_on_dev_certs()

        console.print("[dim]Starting the stack...[/dim]")
        result = docker_utils.run_compose("up", "-d", offline=offline, check=False, capture=True)
        if result.returncode != 0:
            console.print(f"[red]docker compose up failed (exit {result.returncode})[/red]")
            if result.stderr:
                console.print(result.stderr[:1500])
            raise typer.Exit(code=1)

        if wait:
            console.print("[dim]Waiting for services to be healthy...[/dim]")
            ok = docker_utils.wait_until_healthy(timeout=timeout)
            if not ok:
                console.print(f"[yellow]Timeout after {timeout}s — check `docker compose ps`.[/yellow]")
                raise typer.Exit(code=2)

        _print_status_table()
        console.print("[green]Stack is up.[/green]  Open [bold]http://localhost:3100[/bold] for the UI.")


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


# SHA-256 fingerprint of the dev placeholder ES cert. If this still
# matches, the operator is using the shipped-in-repo dev cert and we
# print a loud warning. Real CA certs will never match this fingerprint.
# Populated from `openssl x509 -in infra/configs/elasticsearch/certs/elasticsearch.crt
# -noout -fingerprint -sha256` at the time Fix 7 shipped.
_DEV_ES_CERT_SHA256 = "7e5f2328fc7a2e4fadc7c2f8512c59ce0ffbfd9234b0e89a3075f6819e9b12a5"


def _has_dev_certs() -> bool:
    """Return True if the shipped-in-repo dev placeholder cert is in place.

    Detection is two-fold:
      - SHA-256 of the ES cert matches the placeholder constant above, OR
      - the cert PEM text contains the placeholder CA CN ("Tryn Internal CA").
    Either is sufficient — the SHA branch is the authoritative one; the
    text branch is a fallback in case the operator regenerated the cert
    but kept the same placeholder CN.
    """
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
    """True if this host has a network interface with a non-loopback IPv4.

    Used by Fix 7 to refuse startup when dev certs are in place and the
    stack would be reachable from outside localhost.
    """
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
        or local_ip.startswith("169.254.")  # link-local
        or local_ip == "0.0.0.0"
    )


def _warn_on_dev_certs() -> None:
    """Print a blocking-style warning if dev placeholder certs are present.

    The dev certs in infra/configs/elasticsearch/certs/ are self-signed
    placeholders. They are fine for local development but are unsafe to
    use on any network where an attacker could MITM the connection.
    """
    if not _has_dev_certs():
        return
    console.print(
        "\n[bold red]!!! DEV PLACEHOLDER TLS CERTIFICATES DETECTED !!![/bold red]"
    )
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
        # Refuse to start — this is the most dangerous case: someone is
        # about to expose dev certs to a corporate network or the
        # internet. Block with a clear red error.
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

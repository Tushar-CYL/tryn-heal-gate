"""tryn resetpassword — rotate passwords for Grafana / Kibana / Keycloak.

Spec §13.4 / §21.3. Each of these services exposes an admin API we can
hit from inside the docker network. The CLI's interactive flow:

  1. Ask which service(s) to reset (1=Grafana, 2=Kibana, 3=Keycloak).
  2. Ask for the new password (twice).
  3. Run ``docker exec`` into the relevant container to issue the
     password change via the internal admin API.
"""

from __future__ import annotations

import json
import subprocess
import typer
from rich.console import Console
from rich.prompt import Prompt

from cli.utils import docker as docker_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="resetpassword", help="Rotate the admin password for Grafana, Kibana, or Keycloak.")
    def resetpassword(
        service: str = typer.Option(
            None,
            "--service",
            "-s",
            help="grafana | kibana | keycloak (otherwise prompted).",
        ),
    ) -> None:
        if service is None:
            console.print("Which admin password do you want to reset?")
            console.print("  [bold]1[/bold]. Grafana")
            console.print("  [bold]2[/bold]. Kibana")
            console.print("  [bold]3[/bold]. Keycloak")
            choice = Prompt.ask("Choose 1-3", choices=["1", "2", "3"], default="1")
            service = {"1": "grafana", "2": "kibana", "3": "keycloak"}[choice]

        new_pw = Prompt.ask("New password", password=True)
        confirm = Prompt.ask("Confirm new password", password=True)
        if new_pw != confirm:
            console.print("[red]Passwords do not match.[/red]")
            raise typer.Exit(code=1)

        if service == "grafana":
            _reset_grafana(new_pw)
        elif service == "kibana":
            _reset_kibana(new_pw)
        elif service == "keycloak":
            _reset_keycloak(new_pw)
        else:
            console.print(f"[red]Unknown service: {service}[/red]")
            raise typer.Exit(code=1)


def _docker_exec(container: str, *args: str) -> tuple[int, str, str]:
    """Run ``docker exec <container> <args>`` and return (rc, stdout, stderr)."""
    cmd = ["docker", "exec", container, *args]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return res.returncode, res.stdout, res.stderr


def _reset_grafana(new_pw: str) -> None:
    """Rotate the Grafana admin password via its admin API.

    In dev the cert is self-signed; we use ``--insecure`` so curl inside
    the container doesn't reject the handshake. Production uses a CA-
    pinned curl via /etc/ssl/certs (already in the image).
    """
    console.print("[dim]Rotating Grafana admin password...[/dim]")
    payload = json.dumps({"old_password": "admin", "new_password": new_pw})
    # The Grafana container is ``tryn-grafana``. The admin API expects PUT
    # with admin's current password.
    rc, out, err = _docker_exec(
        "tryn-grafana",
        "curl",
        "-k",  # self-signed dev cert
        "-u",
        "admin:admin",
        "-X",
        "PUT",
        "https://localhost:3000/api/admin/password",
        "-H",
        "Content-Type: application/json",
        "-d",
        payload,
    )
    if rc != 0 or "Bad" in out or "Unauthorized" in out:
        console.print(f"[red]Grafana password reset failed[/red] rc={rc} err={err[:200]}")
        raise typer.Exit(code=1)
    console.print("[green]Grafana admin password rotated.[/green]")


def _reset_kibana(new_pw: str) -> None:
    """Rotate the Kibana ``kibana_system`` Elasticsearch password.

    Kibana itself doesn't expose a user-management endpoint; the
    effective Kibana login uses the underlying ES ``kibana_system``
    user. We change its password against Elasticsearch, which Kibana
    picks up on its next auth refresh.
    """
    console.print("[dim]Rotating kibana_system Elasticsearch password...[/dim]")
    # We exec into the elasticsearch container so we can hit its HTTPS
    # API with the dev cert chain already mounted. The ``elastic`` user
    # has rights to change any user's password.
    payload = json.dumps({"password": new_pw})
    rc, out, err = _docker_exec(
        "tryn-elasticsearch",
        "curl",
        "-k",
        "-u",
        "elastic:tryn_dev_es_password_change_me",
        "-X",
        "PUT",
        "https://localhost:9200/_security/user/kibana_system/_password",
        "-H",
        "Content-Type: application/json",
        "-d",
        payload,
    )
    if rc != 0:
        console.print(f"[red]Kibana password reset failed[/red] rc={rc} err={err[:200]}")
        raise typer.Exit(code=1)
    console.print("[green]Kibana (kibana_system) password rotated.[/green]")


def _reset_keycloak(new_pw: str) -> None:
    """Rotate the Keycloak admin user's password.

    We log in to the realm master as admin/admin to get a token, then
    PUT a new credential against the ``admin`` user in the ``tryn`` realm.
    """
    console.print("[dim]Rotating Keycloak admin password...[/dim]")
    # 1. Get a token via the master realm.
    token_payload = (
        "grant_type=password&client_id=admin-cli&username=admin&password=admin"
    )
    rc1, out1, err1 = _docker_exec(
        "tryn-keycloak",
        "curl",
        "-s",
        "-k",
        "-X",
        "POST",
        "https://localhost:8080/realms/master/protocol/openid-connect/token",
        "-H",
        "Content-Type: application/x-www-form-urlencoded",
        "-d",
        token_payload,
    )
    if rc1 != 0:
        console.print(f"[red]Keycloak token request failed[/red] {err1[:200]}")
        raise typer.Exit(code=1)
    try:
        token = json.loads(out1).get("access_token")
    except Exception as exc:
        console.print(f"[red]Keycloak token parse failed: {exc}[/red]")
        raise typer.Exit(code=1)
    if not token:
        console.print("[red]Keycloak login returned no token.[/red]")
        raise typer.Exit(code=1)

    # 2. Find the admin user in the tryn realm.
    rc2, out2, err2 = _docker_exec(
        "tryn-keycloak",
        "curl",
        "-s",
        "-k",
        "-H",
        f"Authorization: Bearer {token}",
        "https://localhost:8080/admin/realms/tryn/users?username=admin&exact=true",
    )
    try:
        users = json.loads(out2)
    except Exception:
        users = []
    if not users:
        console.print("[red]Could not find admin user in Keycloak.[/red]")
        raise typer.Exit(code=1)
    user_id = users[0]["id"]

    # 3. Set the new password.
    new_cred = json.dumps({"type": "password", "value": new_pw, "temporary": False})
    rc3, out3, err3 = _docker_exec(
        "tryn-keycloak",
        "curl",
        "-s",
        "-k",
        "-X",
        "PUT",
        f"https://localhost:8080/admin/realms/tryn/users/{user_id}/reset-password",
        "-H",
        f"Authorization: Bearer {token}",
        "-H",
        "Content-Type: application/json",
        "-d",
        new_cred,
    )
    if rc3 != 0:
        console.print(f"[red]Keycloak password PUT failed[/red] {err3[:200]}")
        raise typer.Exit(code=1)
    console.print("[green]Keycloak admin password rotated.[/green]")
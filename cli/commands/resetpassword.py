"""tryn resetpassword — rotate a UI service password by email.

Spec §13.4 / §21.3. Flow:

  1. Ask for the operator's email; verify it matches the configured admin
     (``~/.tryn/config.yml``). Unknown email → friendly error + hints.
  2. Choose which password to reset:
       [1] Tryn UI          (control plane, via Keycloak OIDC)
       [2] Grafana
       [3] Kibana           (kibana_system in Elasticsearch)
       [4] Keycloak admin   (master realm — asks current password first)
       [5] All of the above
  3. Prompt for the new password twice; validate (min 8, must match).
  4. Refuse if the target service isn't running.
  5. Rotate via each service's admin API (docker exec into the container),
     then mirror the new value into ``.env`` so the rest of the tooling
     stays consistent. No container restart is needed.
"""

from __future__ import annotations

import json
import subprocess

import typer
from rich.console import Console

from cli.utils import docker as docker_utils
from cli.utils import prompts
from cli.utils import tryn_config as cfg

console = Console()

MIN_PASSWORD_LEN = 8

# Menu label -> internal id.
_CHOICES = [
    "Tryn UI          (control plane)",
    "Grafana",
    "Kibana",
    "Keycloak admin   (master admin account)",
    "All of the above",
]
_CHOICE_IDS = ["tryn-ui", "grafana", "kibana", "keycloak", "all"]

# service id -> the container that must be running for the reset to work.
_REQUIRED_CONTAINER = {
    "tryn-ui": "keycloak",
    "grafana": "grafana",
    "kibana": "elasticsearch",
    "keycloak": "keycloak",
}


def register(app: typer.Typer) -> None:
    @app.command(name="resetpassword", help="Reset a UI service password by email (Tryn UI / Grafana / Kibana / Keycloak).")
    def resetpassword(
        email: str = typer.Option(None, "--email", "-e", help="Admin email (otherwise prompted)."),
        service: str = typer.Option(None, "--service", "-s", help="tryn-ui | grafana | kibana | keycloak | all."),
    ) -> None:
        console.print("[bold]Tryn-Observed — reset password[/bold]\n")

        # 1. Email lookup.
        admin_email = _verify_email(email)

        # 2. Choose target.
        target = service
        if target is None:
            chosen = prompts.ask_select("Which password do you want to reset?", _CHOICES)
            target = _CHOICE_IDS[_CHOICES.index(chosen)]
        if target not in _CHOICE_IDS:
            console.print(f"[red]Unknown service: {target}[/red]")
            raise typer.Exit(code=1)

        # 3. New password (validated).
        new_pw = _prompt_new_password()

        # 4 + 5. Execute.
        targets = ["tryn-ui", "grafana", "kibana", "keycloak"] if target == "all" else [target]
        for t in targets:
            _ensure_running(t)
        for t in targets:
            _reset_one(t, admin_email, new_pw)

        console.print("\n[green]Done.[/green]")


# --------------------------------------------------------------------------- #
# Steps
# --------------------------------------------------------------------------- #
def _verify_email(email: str | None) -> str:
    admin_email = (cfg.load_config().get("admin", {}) or {}).get("email")
    if email is None:
        email = prompts.ask_text("Enter your email:")
    if not admin_email:
        # No config yet — accept but warn (can't verify against anything).
        console.print("[yellow]![/yellow] No configured admin on file (run `tryn start` first). Continuing.")
        return email
    if email.strip().lower() != admin_email.strip().lower():
        console.print(
            f"\n[red]✗ No account found with that email.[/red]\n"
            "  Run  [bold]tryn config --show[/bold]  to check your admin email.\n"
            "  Run  [bold]tryn status[/bold]        to see running services."
        )
        raise typer.Exit(code=1)
    role = (cfg.load_config().get("admin", {}) or {}).get("name") or "admin"
    console.print(f"[green]✓ Account found[/green]  ({role} · {admin_email})\n")
    return admin_email


def _prompt_new_password() -> str:
    while True:
        new_pw = prompts.ask_password("New password:")
        if len(new_pw) < MIN_PASSWORD_LEN:
            console.print(f"[red]✗ Password too short. Minimum {MIN_PASSWORD_LEN} characters.[/red]")
            continue
        confirm = prompts.ask_password("Confirm password:")
        if new_pw != confirm:
            console.print("[red]✗ Passwords do not match. Try again.[/red]")
            continue
        return new_pw


def _ensure_running(service_id: str) -> None:
    container_svc = _REQUIRED_CONTAINER[service_id]
    state = docker_utils.state_of(container_svc)
    if state != "running":
        pretty = {"tryn-ui": "Keycloak (Tryn UI SSO)", "grafana": "Grafana",
                  "kibana": "Elasticsearch (Kibana users)", "keycloak": "Keycloak"}[service_id]
        console.print(
            f"[red]✗ {pretty} is not running[/red] (state: {state}).\n"
            "    Start it first with  [bold]tryn start[/bold]\n"
            f"    or restart with      [bold]tryn restart {container_svc}[/bold]"
        )
        raise typer.Exit(code=1)


def _reset_one(service_id: str, admin_email: str, new_pw: str) -> None:
    if service_id == "grafana":
        _reset_grafana(new_pw)
        _sync_env("GRAFANA_ADMIN_PASSWORD", new_pw)
        _ok("Grafana", admin_email, "http://localhost:3000")
    elif service_id == "kibana":
        _reset_kibana(new_pw)
        _sync_env("KIBANA_ELASTICSEARCH_PASSWORD", new_pw)
        _ok("Kibana", admin_email, "http://localhost:5601")
    elif service_id == "keycloak":
        _reset_keycloak_admin(new_pw)
        _sync_env("KEYCLOAK_ADMIN_PASSWORD", new_pw)
        _ok("Keycloak admin", admin_email, "http://localhost:8080/admin")
    elif service_id == "tryn-ui":
        _reset_tryn_ui(admin_email, new_pw)
        _ok("Tryn UI", admin_email, "http://localhost:3100")


# --------------------------------------------------------------------------- #
# docker exec plumbing
# --------------------------------------------------------------------------- #
def _docker_exec(container: str, *args: str) -> tuple[int, str, str]:
    res = subprocess.run(["docker", "exec", container, *args],
                         capture_output=True, text=True, check=False)
    return res.returncode, res.stdout, res.stderr


def _env(key: str, default: str = "") -> str:
    return cfg.read_env().get(key, default) or default


def _sync_env(key: str, value: str) -> None:
    cfg.set_env({key: value})


def _ok(service: str, email: str, url: str) -> None:
    console.print(f"[green]✓ Password updated[/green]    {service} · {email}")
    console.print(f"  You can now log in at  [bold]{url}[/bold]")


# --------------------------------------------------------------------------- #
# Per-service reset implementations
# --------------------------------------------------------------------------- #
def _reset_grafana(new_pw: str) -> None:
    """Grafana admin API: PUT /api/admin/users/1/password (server admin)."""
    console.print("[dim]Rotating Grafana admin password…[/dim]")
    current = _env("GRAFANA_ADMIN_PASSWORD", "admin")
    user = _env("GRAFANA_ADMIN_USER", "admin")
    payload = json.dumps({"password": new_pw})
    rc, out, err = _docker_exec(
        "tryn-grafana", "curl", "-k", "-s", "-u", f"{user}:{current}",
        "-X", "PUT", "https://localhost:3000/api/admin/users/1/password",
        "-H", "Content-Type: application/json", "-d", payload,
    )
    if rc != 0 or '"message"' in out and "updated" not in out.lower():
        # Fall back to the self-service endpoint if the admin route is blocked.
        rc, out, err = _docker_exec(
            "tryn-grafana", "curl", "-k", "-s", "-u", f"{user}:{current}",
            "-X", "PUT", "https://localhost:3000/api/user/password",
            "-H", "Content-Type: application/json",
            "-d", json.dumps({"oldPassword": current, "newPassword": new_pw, "confirmNew": new_pw}),
        )
    if rc != 0:
        console.print(f"[red]Grafana password reset failed[/red] rc={rc} {err[:200]}")
        raise typer.Exit(code=1)


def _reset_kibana(new_pw: str) -> None:
    """Change the ES ``kibana_system`` user password (Kibana's effective login)."""
    console.print("[dim]Rotating kibana_system Elasticsearch password…[/dim]")
    es_user = _env("ELASTICSEARCH_USERNAME", "elastic")
    es_pw = _env("ELASTIC_PASSWORD", "changeme")
    payload = json.dumps({"password": new_pw})
    rc, out, err = _docker_exec(
        "tryn-elasticsearch", "curl", "-k", "-s", "-u", f"{es_user}:{es_pw}",
        "-X", "PUT", "https://localhost:9200/_security/user/kibana_system/_password",
        "-H", "Content-Type: application/json", "-d", payload,
    )
    if rc != 0 or "error" in out.lower():
        console.print(f"[red]Kibana password reset failed[/red] rc={rc} {(err or out)[:200]}")
        raise typer.Exit(code=1)


def _reset_keycloak_admin(new_pw: str) -> None:
    """Rotate the Keycloak master-realm admin account.

    Root account → ask for the current password first as a safety check;
    it's used to obtain the admin token, so a wrong current password fails
    the auth and aborts before anything changes.
    """
    console.print("[dim]Rotating Keycloak admin password…[/dim]")
    admin_user = _env("KEYCLOAK_ADMIN", "admin")
    current = prompts.ask_password("Current Keycloak admin password (safety check):")
    token = _keycloak_token(admin_user, current)
    user_id = _keycloak_user_id(token, "master", admin_user)
    if not user_id:
        console.print("[red]Could not find the Keycloak admin user in the master realm.[/red]")
        raise typer.Exit(code=1)
    _keycloak_set_password(token, "master", user_id, new_pw)


def _reset_tryn_ui(admin_email: str, new_pw: str) -> None:
    """Reset the operator's control-plane login via Keycloak OIDC.

    Tryn UI sits behind Keycloak, so we update the user in the ``tryn`` realm.
    We look the user up by the admin email; if there's no email-named user we
    fall back to the realm's ``admin`` account.
    """
    console.print("[dim]Rotating Tryn UI (Keycloak OIDC) password…[/dim]")
    realm = _env("KEYCLOAK_REALM", "tryn")
    admin_user = _env("KEYCLOAK_ADMIN", "admin")
    admin_pw = _env("KEYCLOAK_ADMIN_PASSWORD", "admin")
    token = _keycloak_token(admin_user, admin_pw)
    user_id = (
        _keycloak_user_id(token, realm, admin_email)
        or _keycloak_user_id(token, realm, "admin")
    )
    if not user_id:
        console.print(f"[red]No control-plane user found in realm '{realm}'.[/red]")
        raise typer.Exit(code=1)
    _keycloak_set_password(token, realm, user_id, new_pw)


# --------------------------------------------------------------------------- #
# Keycloak admin REST helpers
# --------------------------------------------------------------------------- #
def _keycloak_token(username: str, password: str) -> str:
    body = (f"grant_type=password&client_id=admin-cli&username={username}&password={password}")
    rc, out, err = _docker_exec(
        "tryn-keycloak", "curl", "-s", "-k", "-X", "POST",
        "https://localhost:8080/realms/master/protocol/openid-connect/token",
        "-H", "Content-Type: application/x-www-form-urlencoded", "-d", body,
    )
    if rc != 0:
        console.print(f"[red]Keycloak token request failed[/red] {err[:200]}")
        raise typer.Exit(code=1)
    try:
        token = json.loads(out).get("access_token")
    except Exception:
        token = None
    if not token:
        console.print("[red]Keycloak login failed — check the current password.[/red]")
        raise typer.Exit(code=1)
    return token


def _keycloak_user_id(token: str, realm: str, username: str) -> str | None:
    rc, out, _ = _docker_exec(
        "tryn-keycloak", "curl", "-s", "-k", "-H", f"Authorization: Bearer {token}",
        f"https://localhost:8080/admin/realms/{realm}/users?username={username}&exact=true",
    )
    if rc != 0:
        return None
    try:
        users = json.loads(out)
        return users[0]["id"] if users else None
    except Exception:
        return None


def _keycloak_set_password(token: str, realm: str, user_id: str, new_pw: str) -> None:
    cred = json.dumps({"type": "password", "value": new_pw, "temporary": False})
    rc, _, err = _docker_exec(
        "tryn-keycloak", "curl", "-s", "-k", "-X", "PUT",
        f"https://localhost:8080/admin/realms/{realm}/users/{user_id}/reset-password",
        "-H", f"Authorization: Bearer {token}",
        "-H", "Content-Type: application/json", "-d", cred,
    )
    if rc != 0:
        console.print(f"[red]Keycloak password update failed[/red] {err[:200]}")
        raise typer.Exit(code=1)

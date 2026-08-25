"""The interactive first-run setup wizard.

Shared by ``tryn start`` (runs it when ``~/.tryn/config.yml`` is absent)
and ``tryn config`` (always re-runs it). Collects admin identity, LLM
config (with a live connection test), notification settings, and
deployment mode; then:

  * generates strong secrets for any dev-default ``.env`` values;
  * writes the operator's answers to ``~/.tryn/config.yml``;
  * writes the corresponding values into ``.env``;
  * regenerates the LiteLLM routing config for the chosen provider;
  * writes the one-time credentials file.

It does NOT start any containers — that's the caller's job.
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.rule import Rule

from cli.utils import llm as llm_utils
from cli.utils import prompts
from cli.utils import tryn_config as cfg

console = Console()


def run_wizard(*, reconfigure: bool = False) -> dict[str, Any]:
    """Run the full setup wizard and persist the result. Returns the config."""
    existing = cfg.load_config()
    title = "reconfigure" if reconfigure else "first time setup"
    console.print(Rule(f"[bold]Tryn-Observed — {title}[/bold]"))
    console.print("  Let's configure your platform. This takes about 2 minutes.\n")

    admin_email, admin_name, platform_name = _ask_identity(existing)
    llm_cfg, llm_env = _ask_llm(existing)
    notif_cfg, notif_env = _ask_notifications(existing)
    deployment = _ask_deployment(existing)

    # ---- Persist ---------------------------------------------------------- #
    # 1. Generate strong secrets for any dev-default .env values (fresh install).
    generated = cfg.ensure_strong_secrets()

    # 2. Write the non-secret .env values from the wizard answers.
    env_updates: dict[str, str] = {
        "PLATFORM_NAME": _quote(platform_name),
        "APPROVER_EMAILS": admin_email,
        "ALERT_EMAIL": admin_email,
    }
    if deployment == "compose":
        env_updates["TRYN_PUBLIC_URL"] = "http://localhost:8000"
    env_updates.update(llm_env)
    env_updates.update(notif_env)
    cfg.set_env(env_updates)

    # 3. Regenerate the LiteLLM routing config for the chosen provider.
    provider = llm_utils.provider_by_key(llm_cfg["provider"])
    llm_utils.write_litellm_config(
        provider, llm_cfg["model"], base_url=llm_cfg.get("api_base") or None
    )

    # 4. Save the wizard answers (no secrets) to ~/.tryn/config.yml.
    config: dict[str, Any] = {
        "admin": {"email": admin_email, "name": admin_name},
        "platform_name": platform_name,
        "llm": llm_cfg,
        "notifications": notif_cfg,
        "deployment": deployment,
        "configured": True,
    }
    cfg.save_config(config)

    # 5. Write the one-time credentials file (first configure only, or when
    #    new secrets were generated this run).
    if generated:
        _write_creds(admin_email, generated)

    console.print("\n[green]Configuration saved to[/green] "
                  f"[bold]{cfg.config_path()}[/bold]\n")
    return config


# --------------------------------------------------------------------------- #
# Sections
# --------------------------------------------------------------------------- #
def _ask_identity(existing: dict[str, Any]) -> tuple[str, str, str]:
    admin = existing.get("admin", {})
    admin_email = prompts.ask_text("Admin email:", default=admin.get("email"))
    admin_name = prompts.ask_text("Admin name:", default=admin.get("name"))
    platform_name = prompts.ask_text(
        "Platform name (shown in UI):",
        default=existing.get("platform_name") or "Tryn-Observed",
    )
    return admin_email, admin_name, platform_name


def _ask_llm(existing: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    console.print(Rule("[bold]LLM configuration[/bold]"))
    prev = existing.get("llm", {})

    mode = prompts.ask_select(
        "Mode:",
        ["Online  — use an external API provider",
         "Offline — use Ollama (local, no internet needed)"],
        default=("Offline — use Ollama (local, no internet needed)"
                 if prev.get("mode") == "offline" else None),
    )
    offline = mode.startswith("Offline")

    if offline:
        provider = llm_utils.OLLAMA
        model = prompts.ask_text(
            f"Model name (press Enter for default: {provider.default_model}):",
            default=prev.get("model") or provider.default_model,
        ) or provider.default_model
        base_url = prompts.ask_text(
            "Ollama URL:", default=prev.get("api_base") or "http://ollama:11434"
        )
        console.print(f"[dim]Checking Ollama at {base_url}...[/dim]")
        ok, detail = llm_utils.test_connection(provider, "", model, base_url=base_url)
        _report_conn(ok, "Ollama", detail)
        llm_cfg = {"mode": "offline", "provider": "ollama", "model": model,
                   "api_base": base_url}
        env = {"LITELLM_PROVIDER": "ollama",
               "LITELLM_MODEL": llm_utils.full_model_name(provider, model),
               "OLLAMA_URL": base_url,
               "OLLAMA_MODEL": llm_utils.raw_model_name(provider, model)}
        return llm_cfg, env

    # Online
    labels = [p.label for p in llm_utils.PROVIDERS]
    default_label = None
    if prev.get("provider"):
        try:
            default_label = llm_utils.provider_by_key(prev["provider"]).label
        except KeyError:
            default_label = None
    chosen = prompts.ask_select("Provider:", labels, default=default_label)
    provider = llm_utils.provider_by_label(chosen)

    api_base = ""
    if provider.needs_base_url:
        api_base = prompts.ask_text(
            "Endpoint base URL (OpenAI-compatible):",
            default=prev.get("api_base") or "https://api.openai.com/v1",
        )

    api_key = prompts.ask_password("API key:")
    model = prompts.ask_text(
        f"Model name (press Enter for default: {provider.default_model}):",
        default=prev.get("model") or provider.default_model,
    ) or provider.default_model

    console.print(f"[dim]Testing connection to {provider.label}...[/dim]")
    ok, detail = llm_utils.test_connection(provider, api_key, model, base_url=api_base or None)
    _report_conn(ok, provider.label, detail)
    if not ok:
        if not prompts.ask_confirm(
            "Connection test failed. Save this config anyway and continue?",
            default=True,
        ):
            raise SystemExit("Aborted at LLM configuration.")

    llm_cfg = {"mode": "online", "provider": provider.key, "model": model,
               "api_base": api_base}
    env = {"LITELLM_PROVIDER": provider.litellm_prefix,
           "LITELLM_MODEL": llm_utils.full_model_name(provider, model)}
    if provider.env_key and api_key:
        env[provider.env_key] = api_key
    if provider.needs_base_url and api_base:
        env["OPENAI_API_BASE"] = api_base
    return llm_cfg, env


def _ask_notifications(existing: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    console.print(Rule("[bold]Notification config  (for human approval alerts)[/bold]"))
    prev = existing.get("notifications", {})
    env: dict[str, str] = {}

    slack_enabled = prompts.ask_confirm(
        "Enable Slack notifications?", default=bool(prev.get("slack_enabled"))
    )
    slack_webhook = ""
    if slack_enabled:
        slack_webhook = prompts.ask_text(
            "Slack webhook URL:", default=prev.get("slack_webhook")
        )
        if _verify_slack(slack_webhook):
            console.print("  [green]✓[/green] Slack webhook verified")
        else:
            console.print("  [yellow]![/yellow] Could not verify Slack webhook (saved anyway)")
        env["SLACK_WEBHOOK_URL"] = slack_webhook
    else:
        env["SLACK_WEBHOOK_URL"] = ""

    email_enabled = prompts.ask_confirm(
        "Enable email notifications?", default=bool(prev.get("email_enabled"))
    )
    smtp: dict[str, str] = {}
    if email_enabled:
        smtp["SMTP_HOST"] = prompts.ask_text("SMTP host:", default=prev.get("smtp_host"))
        smtp["SMTP_PORT"] = prompts.ask_text("SMTP port:", default=prev.get("smtp_port") or "587")
        smtp["SMTP_USER"] = prompts.ask_text("SMTP username:", default=prev.get("smtp_user"))
        smtp["SMTP_PASSWORD"] = prompts.ask_password("SMTP password:")
        smtp["SMTP_FROM"] = prompts.ask_text("From address:", default=prev.get("smtp_from"))
        env.update(smtp)

    notif_cfg = {
        "slack_enabled": slack_enabled,
        "slack_webhook": slack_webhook,
        "email_enabled": email_enabled,
        "smtp_host": smtp.get("SMTP_HOST", ""),
        "smtp_port": smtp.get("SMTP_PORT", ""),
        "smtp_user": smtp.get("SMTP_USER", ""),
        "smtp_from": smtp.get("SMTP_FROM", ""),
    }
    return notif_cfg, env


def _ask_deployment(existing: dict[str, Any]) -> str:
    console.print(Rule("[bold]Deployment mode[/bold]"))
    choice = prompts.ask_select(
        "How will you run Tryn-Observed?",
        ["Single machine (Docker Compose)", "Kubernetes cluster (Helm)"],
        default=("Kubernetes cluster (Helm)"
                 if existing.get("deployment") == "k8s" else None),
    )
    return "k8s" if choice.startswith("Kubernetes") else "compose"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _report_conn(ok: bool, name: str, detail: str) -> None:
    if ok:
        console.print(f"  [green]✓[/green] Connection successful · {detail}")
    else:
        console.print(f"  [yellow]✗[/yellow] Connection to {name} failed · {detail}")


def _verify_slack(webhook: str) -> bool:
    if not webhook.startswith("http"):
        return False
    try:
        import httpx

        r = httpx.post(webhook, json={"text": "Tryn-Observed: setup test ✓"}, timeout=8.0)
        return r.status_code in (200, 204)
    except Exception:  # noqa: BLE001
        return False


def _quote(value: str) -> str:
    """Quote a .env value if it contains spaces."""
    if " " in value and not (value.startswith('"') and value.endswith('"')):
        return f'"{value}"'
    return value


def _write_creds(admin_email: str, generated: dict[str, str]) -> None:
    """Write init-creds.txt from the freshly generated secrets."""
    label_map = {
        "KEYCLOAK_ADMIN_PASSWORD": "Control plane / Keycloak",
        "GRAFANA_ADMIN_PASSWORD": "Grafana (admin)",
        "ELASTIC_PASSWORD": "Elasticsearch (elastic)",
        "KIBANA_ELASTICSEARCH_PASSWORD": "Kibana (kibana_system)",
        "POSTGRES_PASSWORD": "PostgreSQL (tryn)",
        "REDIS_PASSWORD": "Redis",
    }
    lines: list[tuple[str, str]] = []
    for key, label in label_map.items():
        if key in generated:
            lines.append((label, generated[key]))
    path = cfg.write_init_creds(admin_email, lines)
    console.print(f"  [green]✓[/green] Credentials written to [bold]{path}[/bold] (chmod 600)")

"""tryn config — re-run the configuration wizard (or show/patch raw values).

Spec §13.4. The default action re-runs the interactive setup wizard so the
operator can change the admin identity, LLM provider/model, notifications,
or deployment mode — the same flow as first-run ``tryn start``, with the
current answers pre-filled. Advanced escape hatches:

  * ``tryn config --show``          print the saved config.yml + .env keys.
  * ``tryn config --set KEY=VALUE`` patch a single .env value (repeatable).
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from cli.commands import wizard
from cli.utils import docker as docker_utils
from cli.utils import tryn_config as cfg

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="config", help="Re-run the setup wizard (or --show / --set KEY=VALUE).")
    def config(
        set_value: list[str] = typer.Option(
            None, "--set", "-s", help="Set KEY=VALUE in .env (repeatable). Skips the wizard."
        ),
        show: bool = typer.Option(
            False, "--show", help="Print the current config.yml + .env instead of editing."
        ),
    ) -> None:
        if show:
            _print_config()
            return
        if set_value:
            _apply_updates(set_value)
            return
        # Default: re-run the wizard.
        wizard.run_wizard(reconfigure=True)
        console.print(
            "[green]Configuration updated.[/green]  Apply it with "
            "[bold]tryn restart[/bold] (or [bold]tryn start[/bold] if the stack is down)."
        )


def _apply_updates(pairs: list[str]) -> None:
    updates: dict[str, str] = {}
    for pair in pairs:
        if "=" not in pair:
            console.print(f"[red]Bad KEY=VALUE: {pair!r}[/red]")
            raise typer.Exit(code=1)
        k, v = pair.split("=", 1)
        updates[k.strip()] = v
    cfg.set_env(updates)
    console.print(f"[green]Updated {cfg.env_path()}[/green] ({len(updates)} keys)")


def _print_config() -> None:
    conf = cfg.load_config()
    if conf:
        table = Table(title=f"{cfg.config_path()}", show_lines=False)
        table.add_column("Setting", style="cyan")
        table.add_column("Value", style="dim")
        table.add_row("admin.email", str(conf.get("admin", {}).get("email", "")))
        table.add_row("admin.name", str(conf.get("admin", {}).get("name", "")))
        table.add_row("platform_name", str(conf.get("platform_name", "")))
        table.add_row("llm.mode", str(conf.get("llm", {}).get("mode", "")))
        table.add_row("llm.provider", str(conf.get("llm", {}).get("provider", "")))
        table.add_row("llm.model", str(conf.get("llm", {}).get("model", "")))
        table.add_row("notifications.slack", str(conf.get("notifications", {}).get("slack_enabled", "")))
        table.add_row("notifications.email", str(conf.get("notifications", {}).get("email_enabled", "")))
        table.add_row("deployment", str(conf.get("deployment", "")))
        console.print(table)
    else:
        console.print("[yellow]No config.yml yet — run `tryn start` or `tryn config`.[/yellow]")

    env = docker_utils.load_env_file(cfg.env_path())
    if not env:
        return
    # Show .env keys but mask anything secret-looking.
    env_table = Table(title=f"{cfg.env_path()}", show_lines=False)
    env_table.add_column("Key", style="cyan")
    env_table.add_column("Value", style="dim")
    for k, v in sorted(env.items()):
        if any(t in k for t in ("PASSWORD", "SECRET", "KEY", "TOKEN")) and v:
            v = v[:4] + "••••" if len(v) > 4 else "••••"
        env_table.add_row(k, v)
    console.print(env_table)

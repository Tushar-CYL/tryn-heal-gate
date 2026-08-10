"""tryn config — read/write the .env file.

Spec §13.4. The CLI surfaces the current `.env` and lets the user change
a single key via ``tryn config set KEY=VALUE``. We deliberately do not
write inside the compose file — overrides belong in `.env`.
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from cli.utils import docker as docker_utils

console = Console()


def register(app: typer.Typer) -> None:
    @app.command(name="config", help="Read or update .env entries.")
    def config(
        set_value: list[str] = typer.Option(
            None,
            "--set",
            "-s",
            help="Set KEY=VALUE (repeatable).",
        ),
        show: bool = typer.Option(True, "--show/--no-show", help="Print the current .env contents."),
    ) -> None:
        env_path = docker_utils.repo_root() / ".env"
        if set_value:
            _apply_updates(env_path, set_value)
        if show:
            _print_env(env_path)


def _apply_updates(env_path, pairs: list[str]) -> None:
    """Update or append each KEY=VALUE in the .env file."""
    if not env_path.exists():
        env_path.write_text("", encoding="utf-8")
    existing = env_path.read_text(encoding="utf-8").splitlines()
    keys_to_set = {}
    for pair in pairs:
        if "=" not in pair:
            console.print(f"[red]Bad KEY=VALUE: {pair!r}[/red]")
            raise typer.Exit(code=1)
        k, v = pair.split("=", 1)
        keys_to_set[k.strip()] = v
    new_lines = []
    seen = set()
    for line in existing:
        if "=" in line and not line.strip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key in keys_to_set:
                new_lines.append(f"{key}={keys_to_set[key]}")
                seen.add(key)
                continue
        new_lines.append(line)
    for k, v in keys_to_set.items():
        if k not in seen:
            new_lines.append(f"{k}={v}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    console.print(f"[green]Updated {env_path}[/green] ({len(keys_to_set)} keys)")


def _print_env(env_path) -> None:
    if not env_path.exists():
        console.print(f"[yellow]{env_path} does not exist. Run `tryn install` first.[/yellow]")
        return
    data = docker_utils.load_env_file(env_path)
    if not data:
        console.print(f"[dim]{env_path} is empty.[/dim]")
        return
    table = Table(title=f"{env_path}", show_lines=False)
    table.add_column("Key", style="cyan")
    table.add_column("Value", style="dim")
    for k, v in sorted(data.items()):
        table.add_row(k, v)
    console.print(table)

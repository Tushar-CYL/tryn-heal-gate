"""
Tryn CLI — operator surface for the Tryn-Observed platform.

Spec §13 + §21. Implemented with Typer; commands are wired through
``cli.commands.*`` modules. Each module exposes a ``register(app)`` function
that attaches its sub-commands to the top-level ``tryn`` command tree.

Usage after `pip install -e .`:
    tryn install
    tryn start
    tryn status
    tryn logs gate --tail 50
    tryn resetpassword
    tryn backup
    tryn restore <path>
    tryn stop
    tryn update
    tryn config
    tryn reset
"""

from __future__ import annotations

import typer
from rich.console import Console

from cli.commands import (
    backup,
    config,
    doctor,
    install,
    logs,
    reset,
    resetpassword,
    restart,
    restore,
    start,
    status,
    stop,
    update,
)


console = Console()
app = typer.Typer(
    name="tryn",
    help="Tryn-Observed operator CLI.",
    no_args_is_help=True,
    rich_markup_mode="rich",
    add_completion=False,
)

# Register every sub-command from its module. Each module exposes a
# ``register(app)`` function that calls ``app.command()`` with its own
# callback so we keep all logic local to its file.
for mod in (install, start, stop, restart, status, logs, config, update, backup, restore, reset, resetpassword, doctor):
    mod.register(app)


if __name__ == "__main__":
    app()

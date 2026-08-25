"""Interactive prompt helpers.

Prefer ``questionary`` (nice arrow-key / numbered menus, matches the spec)
but fall back to ``rich.prompt`` when questionary is unavailable or the
terminal isn't a TTY (CI, piped stdin). Every helper works in both worlds
so the wizard never hard-crashes on a bare terminal.
"""

from __future__ import annotations

import sys
from typing import Optional, Sequence

from rich.console import Console
from rich.prompt import Confirm, Prompt

console = Console()


def _has_questionary() -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        import questionary  # noqa: F401

        return True
    except Exception:  # noqa: BLE001
        return False


def ask_text(message: str, default: Optional[str] = None) -> str:
    if _has_questionary():
        import questionary

        ans = questionary.text(message, default=default or "").ask()
        if ans is None:  # Ctrl-C / Ctrl-D
            raise KeyboardInterrupt
        return ans.strip()
    return Prompt.ask(message, default=default).strip() if default else Prompt.ask(message).strip()


def ask_password(message: str) -> str:
    if _has_questionary():
        import questionary

        ans = questionary.password(message).ask()
        if ans is None:
            raise KeyboardInterrupt
        return ans
    return Prompt.ask(message, password=True)


def ask_confirm(message: str, default: bool = True) -> bool:
    if _has_questionary():
        import questionary

        ans = questionary.confirm(message, default=default).ask()
        if ans is None:
            raise KeyboardInterrupt
        return bool(ans)
    return Confirm.ask(message, default=default)


def ask_select(message: str, choices: Sequence[str], default: Optional[str] = None) -> str:
    """Return the chosen entry from ``choices`` (the display string)."""
    if _has_questionary():
        import questionary

        ans = questionary.select(
            message, choices=list(choices), default=default or choices[0]
        ).ask()
        if ans is None:
            raise KeyboardInterrupt
        return ans

    # Fallback: numbered menu via rich.
    console.print(message)
    for i, choice in enumerate(choices, start=1):
        console.print(f"  [bold]{i}[/bold]. {choice}")
    default_idx = "1"
    if default and default in choices:
        default_idx = str(list(choices).index(default) + 1)
    picked = Prompt.ask(
        "Choose",
        choices=[str(i) for i in range(1, len(choices) + 1)],
        default=default_idx,
    )
    return list(choices)[int(picked) - 1]

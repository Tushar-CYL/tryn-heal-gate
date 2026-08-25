"""Persistent operator configuration for the Tryn CLI.

Two stores, by design:

  * ``~/.tryn/config.yml`` — the operator's *answers* to the setup wizard
    (admin identity, LLM mode/provider/model, notification toggles,
    deployment mode). NON-SECRET only. This is what lets ``tryn start``
    skip the wizard on the second and subsequent runs.

  * ``<repo>/.env`` — the values ``docker compose`` actually reads. Secrets
    (API keys, generated passwords) live here and ONLY here. On the first
    configure we replace every ``CHANGE_ME`` / empty secret with a freshly
    generated strong value so the stack boots production-clean instead of
    with baked dev defaults (which ``validate_production()`` rejects).

  * ``~/.tryn/init-creds.txt`` — the one-time credentials dump printed on
    first launch (chmod 600). The operator changes these after first login
    via ``tryn resetpassword``.

Keeping secrets out of ``config.yml`` means the wizard-answer file can be
copied between machines / checked for drift without leaking credentials.
"""

from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path
from typing import Any, Optional

from cli.utils import docker as docker_utils

# --------------------------------------------------------------------------- #
# Locations
# --------------------------------------------------------------------------- #
def tryn_home() -> Path:
    """The ``~/.tryn`` directory, created on demand."""
    home = Path(os.path.expanduser("~")) / ".tryn"
    home.mkdir(parents=True, exist_ok=True)
    return home


def config_path() -> Path:
    return tryn_home() / "config.yml"


def creds_path() -> Path:
    return tryn_home() / "init-creds.txt"


def env_path() -> Path:
    return docker_utils.repo_root() / ".env"


# --------------------------------------------------------------------------- #
# config.yml (wizard answers — non-secret)
# --------------------------------------------------------------------------- #
def load_config() -> dict[str, Any]:
    """Return the parsed ``~/.tryn/config.yml`` (empty dict if absent)."""
    path = config_path()
    if not path.exists():
        return {}
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data or {}
    except Exception:  # noqa: BLE001 — a corrupt file must not crash the CLI
        return {}


def save_config(config: dict[str, Any]) -> None:
    """Write ``config`` to ``~/.tryn/config.yml``."""
    import yaml

    config_path().write_text(
        yaml.safe_dump(config, sort_keys=False, default_flow_style=False),
        encoding="utf-8",
    )


def is_configured() -> bool:
    """True once the wizard has completed at least once."""
    return bool(load_config().get("configured"))


# --------------------------------------------------------------------------- #
# .env read / write (the values compose consumes)
# --------------------------------------------------------------------------- #
def read_env() -> dict[str, str]:
    """Parsed ``.env`` (values with surrounding quotes stripped)."""
    return docker_utils.load_env_file(env_path())


def _ensure_env_exists() -> Path:
    """Make sure ``.env`` exists, seeding from ``.env.example`` if needed."""
    path = env_path()
    if not path.exists():
        example = docker_utils.repo_root() / ".env.example"
        if example.exists():
            path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            path.write_text("", encoding="utf-8")
    return path


def set_env(updates: dict[str, str]) -> None:
    """Update or append ``KEY=value`` pairs in ``.env`` in place.

    Existing keys are rewritten in situ (comments + ordering preserved);
    new keys are appended. Values are written verbatim — the caller quotes
    if a value contains spaces.
    """
    path = _ensure_env_exists()
    existing = path.read_text(encoding="utf-8").splitlines()
    remaining = dict(updates)
    out: list[str] = []
    for line in existing:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                out.append(f"{key}={remaining.pop(key)}")
                continue
        out.append(line)
    for key, value in remaining.items():
        out.append(f"{key}={value}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# Secret generation
# --------------------------------------------------------------------------- #
# Secret .env keys and the style of value each should get. ``pw`` produces a
# human-typable "tryn-<token>" password; ``hex`` produces a 64-char hex string
# (for HMAC / master keys). A value counts as a "dev default" — and is thus
# eligible for generation — when it is empty or contains "CHANGE_ME".
_SECRET_SPECS: dict[str, str] = {
    "POSTGRES_PASSWORD": "pw",
    "REDIS_PASSWORD": "pw",
    "ELASTIC_PASSWORD": "pw",
    "KIBANA_ELASTICSEARCH_PASSWORD": "pw",
    "LITELLM_MASTER_KEY": "hex",
    "KEYCLOAK_ADMIN_PASSWORD": "pw",
    "GRAFANA_ADMIN_PASSWORD": "pw",
    "WEBHOOK_SECRET": "hex",
    "TRYN_APPROVAL_SECRET": "hex",
}


def _is_dev_default(value: Optional[str]) -> bool:
    return value is None or value == "" or "CHANGE_ME" in value


def _gen(style: str) -> str:
    if style == "pw":
        return "tryn-" + secrets.token_urlsafe(15)
    return secrets.token_hex(32)


def ensure_strong_secrets() -> dict[str, str]:
    """Replace every dev-default secret in ``.env`` with a fresh strong value.

    Only touches keys that are still empty / ``CHANGE_ME`` so re-running the
    wizard never rotates a secret an already-running stack depends on.

    Returns the mapping of keys that were newly generated (for the creds dump).
    """
    env = read_env()
    generated: dict[str, str] = {}
    for key, style in _SECRET_SPECS.items():
        if _is_dev_default(env.get(key)):
            generated[key] = _gen(style)
    if generated:
        set_env(generated)
    return generated


def current_secret(key: str) -> Optional[str]:
    """Return the current value of a secret from ``.env``."""
    return read_env().get(key)


# --------------------------------------------------------------------------- #
# init-creds.txt (one-time credentials dump)
# --------------------------------------------------------------------------- #
def write_init_creds(admin_email: str, lines: list[tuple[str, str]]) -> Path:
    """Write the one-time credentials file and lock it down to 0600.

    ``lines`` is a list of ``(label, value)`` pairs.
    """
    path = creds_path()
    body = [
        "Tryn-Observed — initial credentials (CHANGE THESE AFTER FIRST LOGIN)",
        "=" * 68,
        f"Admin email : {admin_email}",
        "",
    ]
    for label, value in lines:
        body.append(f"{label:<28} {value}")
    body.append("")
    body.append("Rotate any of these later with:  tryn resetpassword")
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
    try:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)  # 0600 — best effort on Windows
    except OSError:
        pass
    return path

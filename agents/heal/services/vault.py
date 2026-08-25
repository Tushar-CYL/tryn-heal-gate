"""
HashiCorp Vault client for Tryn-Heal.

Heal primarily uses Vault for:
  - The Webhook signing secret used by external monitoring (Prometheus
    Alertmanager, etc.) to authenticate failure POSTs
  - The mTLS identity SPIFFE SVID for Heal itself (Phase 8 hardening)

In Phase 3 we expose the minimal KV-v2 reader and a health check.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional

import httpx

from heal.config import SETTINGS


log = logging.getLogger("heal.vault")

_CLIENT: Optional[httpx.Client] = None
_LOCK = threading.Lock()


def _c() -> httpx.Client:
    global _CLIENT
    if _CLIENT is None:
        with _LOCK:
            if _CLIENT is None:
                _CLIENT = httpx.Client(
                    headers={"X-Vault-Token": SETTINGS.vault_token},
                    timeout=5.0,
                )
    return _CLIENT


def health_check() -> bool:
    try:
        r = httpx.get(f"{SETTINGS.vault_url}/v1/sys/health", timeout=3.0)
        # 200 (active), 429 (standby), 472/473 (replication) all indicate life.
        return r.status_code in (200, 429, 472, 473)
    except Exception as exc:  # noqa: BLE001
        log.warning("vault health check failed: %r", exc)
        return False


def read_secret(path: str) -> Optional[dict[str, Any]]:
    """Read a KV-v2 secret. Path like 'tryn/heal/webhook_secret' (no leading data/)."""
    try:
        r = _c().get(f"{SETTINGS.vault_url}/v1/tryn/data/{path}")
        if r.status_code != 200:
            return None
        return (r.json().get("data") or {}).get("data")
    except Exception as exc:  # noqa: BLE001
        log.warning("vault read_secret(%s) failed: %r", path, exc)
        return None

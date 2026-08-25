"""
Phase 11 / v1.0.0 — HMAC-signed approval tokens for email-based approval flow.

When a request escalates, the notifier sends an email to every address in
APPROVER_EMAILS. The email contains two deep links:

    https://host/api/gate/approve/{request_id}?token=<hex>&exp=<unix_ts>
    https://host/api/gate/reject/{request_id}?token=<hex>&exp=<unix_ts>

The token is `HMAC-SHA256(TRYN_APPROVAL_SECRET, f"{request_id}|{decision}|{exp}")`.
The expiry is a unix timestamp. Tokens are single-use — the first time one is
validated, it's burned in Redis so it can't be replayed.

Design notes:
- Secret is read from TRYN_APPROVAL_SECRET. If unset, signing fails (the
  notifier just won't include links — operator must use the API directly).
- We never log the secret or the raw token.
- We use `hmac.compare_digest` to prevent timing attacks.
- The HMAC binds the request_id AND the decision so an "approve" token
  cannot be reused to "reject" the same request.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from typing import Optional, Tuple

from gate.services import redis_client


log = logging.getLogger("gate.approval_tokens")

DEFAULT_TTL_SECONDS = 86400  # 24 hours
_DECISIONS = ("approve", "block")


def _secret() -> Optional[str]:
    s = os.environ.get("TRYN_APPROVAL_SECRET", "").strip()
    if not s:
        return None
    return s


def is_configured() -> bool:
    """True if the HMAC secret is set — only then can the notifier sign links."""
    return _secret() is not None


def sign_approval_token(
    request_id: str,
    decision: str,
    *,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> Tuple[str, int]:
    """Return (token_hex, exp_unix) for a (request_id, decision) pair.

    Raises ValueError if the secret is not configured or decision is invalid.
    """
    secret = _secret()
    if secret is None:
        raise ValueError("TRYN_APPROVAL_SECRET is not set")
    if decision not in _DECISIONS:
        raise ValueError(f"decision must be one of {_DECISIONS}, got {decision!r}")
    exp = int(time.time()) + int(ttl_seconds)
    msg = f"{request_id}|{decision}|{exp}".encode("utf-8")
    token = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return token, exp


def verify_approval_token(
    request_id: str,
    decision: str,
    token: str,
    exp: int,
) -> Tuple[bool, str]:
    """Validate token. Returns (ok, reason). Does NOT burn the token.

    Reason values on failure:
        "no_secret"      — TRYN_APPROVAL_SECRET unset on this server
        "bad_decision"   — decision not in ("approve", "block")
        "expired"        — exp < now
        "bad_signature"  — HMAC mismatch
    """
    secret = _secret()
    if secret is None:
        return False, "no_secret"
    if decision not in _DECISIONS:
        return False, "bad_decision"
    try:
        exp_int = int(exp)
    except (TypeError, ValueError):
        return False, "bad_signature"
    if exp_int < int(time.time()):
        return False, "expired"
    msg = f"{request_id}|{decision}|{exp_int}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, token or ""):
        return False, "bad_signature"
    return True, "ok"


def burn_token(token: str, exp: int) -> bool:
    """Atomically mark a token as used. Returns True if it was fresh, False
    if it was already used (or expired). Keyed by full token hex so a
    second validation from the same request_id+decision+exp returns False.
    """
    key = f"tryn:approval_token:{token}"
    # SETNX with TTL — succeeds only if the key doesn't already exist.
    ttl = max(60, int(exp) - int(time.time()))
    return bool(redis_client._c().set(key, "1", ex=ttl, nx=True))


def build_approval_url(
    base_url: str,
    request_id: str,
    decision: str,
    *,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> Optional[str]:
    """Return a fully-qualified URL or None if not configured."""
    try:
        token, exp = sign_approval_token(request_id, decision, ttl_seconds=ttl_seconds)
    except ValueError:
        return None
    base = base_url.rstrip("/")
    return f"{base}/api/gate/{decision}/{request_id}?token={token}&exp={exp}"
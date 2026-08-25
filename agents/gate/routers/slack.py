"""Slack Block Kit action callback for Tryn-Gate (doc §10.2).

POST /gate/slack/action
  Headers:
    X-Slack-Signature: v0=<hex-hmac-sha256>
    X-Slack-Request-Timestamp: <unix-seconds>
  Body: Slack Block Kit action payload (JSON)
  Returns: 200 (Slack requires this)

Verifies the request signature against SLACK_SIGNING_SECRET using
HMAC-SHA256 per the Slack spec
(https://api.slack.com/authentication/verifying-requests-from-slack).
Anti-replay: timestamp must be within 5 minutes of "now".

When SLACK_SIGNING_SECRET is unset this endpoint fails open — logs a
warning and accepts the request. This matches the existing fail-open
pattern for the rate-limit middleware and keeps the dev experience
unblocked. Production deploys MUST set SLACK_SIGNING_SECRET.

Action payload shape (relevant fields):
  {
    "type": "block_actions",
    "user":  {"id": "U123", "username": "alice", ...},
    "actions": [
      {"action_id": "tryn_approve", "value": "<request_id>", "type": "button"},
      {"action_id": "tryn_block",   "value": "<request_id>", "type": "button"}
    ],
    "container": {...},  # the original approval message
    "state": {"values": {...}}  # the scope+time-box chosen in the modal
  }
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request, status

from gate.services import redis_client


log = logging.getLogger("gate.routers.slack")

router = APIRouter(prefix="/gate/slack", tags=["slack"])

# Slack signing-secret window. Per Slack spec: 5 minutes.
SIGNATURE_WINDOW_SECONDS = 5 * 60

# Action IDs the Slack message buttons emit. The "value" of each action
# carries the request_id we look up in Redis.
ACTION_APPROVE = "tryn_approve"
ACTION_BLOCK = "tryn_block"


def _verify_slack_signature(
    *,
    body_bytes: bytes,
    timestamp_header: Optional[str],
    signature_header: Optional[str],
    signing_secret: str,
    now_unix: Optional[float] = None,
) -> bool:
    """Return True if the request signature is valid for the given body.

    Per Slack spec: signing base string is "v0:" + timestamp + ":" + body.
    HMAC-SHA256 that base string with the signing secret, compare against
    the "v0=" prefix of the X-Slack-Signature header (constant-time).
    """
    if not timestamp_header or not signature_header:
        return False
    try:
        ts = float(timestamp_header)
    except (TypeError, ValueError):
        return False
    now = now_unix if now_unix is not None else time.time()
    if abs(now - ts) > SIGNATURE_WINDOW_SECONDS:
        return False  # stale request — replay protection
    # Per Slack spec the base string is built from the timestamp header
    # *as received* (no float→str coercion), so a header of "1700000000"
    # stays "1700000000" rather than "1700000000.0".
    base = b"v0:" + timestamp_header.encode() + b":" + body_bytes
    expected = "v0=" + hmac.new(
        signing_secret.encode(), base, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header or "")


def _extract_request_id_and_decision(payload: dict[str, Any]) -> tuple[Optional[str], str]:
    """Pull (request_id, decision) out of a Slack Block Kit action payload.

    - request_id is in ``actions[0].value``
    - decision is "approve" if action_id is tryn_approve, "block" otherwise
    """
    actions = payload.get("actions") or []
    if not actions:
        return None, "block"
    action = actions[0]
    action_id = action.get("action_id", "")
    request_id = action.get("value")
    decision = "approve" if action_id == ACTION_APPROVE else "block"
    return request_id, decision


@router.post("/action")
async def slack_action(request: Request) -> dict[str, Any]:
    """Receive a Slack Block Kit action and finalize the approval session.

    Always returns 200 to Slack (Slack retries 5xx). Errors are logged,
    not raised.
    """
    body_bytes = await request.body()
    signing_secret = os.environ.get("SLACK_SIGNING_SECRET", "")
    if signing_secret:
        ts = request.headers.get("X-Slack-Request-Timestamp")
        sig = request.headers.get("X-Slack-Signature")
        if not _verify_slack_signature(
            body_bytes=body_bytes,
            timestamp_header=ts,
            signature_header=sig,
            signing_secret=signing_secret,
        ):
            raise HTTPException(status_code=401, detail="invalid signature")
    else:
        log.warning("SLACK_SIGNING_SECRET unset — accepting slack/action without signature (dev mode)")

    # Parse the payload. We re-parse from bytes so signatures verify
    # the exact bytes that were signed.
    try:
        import json as _json
        payload = _json.loads(body_bytes.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        log.warning("slack/action: malformed payload: %r", exc)
        return {"ok": False, "error": "malformed_body"}

    request_id, decision = _extract_request_id_and_decision(payload)
    if not request_id:
        log.warning("slack/action: payload missing request_id")
        return {"ok": False, "error": "missing_request_id"}

    # Look up the approval session and finalize. We import the existing
    # _finalize() helper from approvals.py to keep audit/persistence
    # behavior identical.
    from gate.routers.approvals import _finalize

    session = redis_client.read_approval_session(request_id)
    if session is None:
        log.warning("slack/action: no approval session for request_id=%s", request_id)
        return {"ok": False, "error": "no_session"}

    user = payload.get("user") or {}
    approver_email = user.get("username") or user.get("id") or "slack:unknown"
    notes = f"slack:{decision}"

    try:
        _finalize(request_id, "approve" if decision == "approve" else "block", approver_email, notes)
    except HTTPException as exc:
        log.warning("slack/action: finalize failed: %s", exc.detail)
        return {"ok": False, "error": str(exc.detail)}
    return {"ok": True, "request_id": request_id, "decision": decision}

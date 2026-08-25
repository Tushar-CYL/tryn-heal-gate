"""
Approval endpoints per doc §4.4.

Two ways to approve/reject an escalated request:

  POST /gate/approve/{request_id}  -> human approves via API (bearer token)
  POST /gate/reject/{request_id}   -> human rejects via API (bearer token)

  GET  /gate/approve/{request_id}?token=<HMAC>&exp=<unix_ts>
  GET  /gate/reject/{request_id}?token=<HMAC>&exp=<unix_ts>

The GET endpoints are used by the email-based approval flow. When a request
escalates, the notifier sends an email to every address in APPROVER_EMAILS.
The email contains two deep links — one approve, one reject — with HMAC-
signed tokens so the recipient can decide from their mail client without
logging in. Tokens are single-use and expire 24h after the email is sent.

The GET endpoints return a tiny HTML page so the recipient's browser shows
a confirmation ("✓ Approved") or error ("This link has expired or already
been used") instead of raw JSON.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse

from gate.observability import current_trace_id_hex
from gate.schemas import ApproveRequest, ApproveResponse, RejectRequest
from gate.services import audit, postgres, redis_client
from gate.services.approval_tokens import (
    burn_token,
    is_configured,
    verify_approval_token,
)
from gate.fabric import publisher


log = logging.getLogger("gate.routers.approvals")

router = APIRouter(prefix="/gate", tags=["approvals"])


# =============================================================================
# HTML pages returned by the GET endpoints (opened in the user's email client)
# =============================================================================

_HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Tryn-Observed — Approval {outcome}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    background: #0a0a0f; color: #e2e2f0;
    min-height: 100vh; display: flex; align-items: center; justify-content: center;
  }}
  .card {{
    max-width: 480px; margin: 24px; padding: 32px;
    background: #16161f; border: 1px solid #1e1e2e; border-radius: 8px;
  }}
  h1 {{ font-size: 20px; margin-bottom: 12px; font-weight: 600; }}
  .ok {{ color: #10b981; }}
  .err {{ color: #ef4444; }}
  p {{ font-size: 14px; line-height: 1.6; color: #8888aa; margin-bottom: 8px; }}
  code {{
    font-family: monospace; font-size: 12px;
    background: #0a0a0f; border: 1px solid #1e1e2e;
    padding: 2px 6px; border-radius: 3px; color: #a78bfa;
  }}
  .hint {{ font-size: 12px; margin-top: 16px; }}
</style>
</head>
<body>
<div class="card">
  <h1 class="{cls}">{icon} {heading}</h1>
  <p>{body}</p>
  <p class="hint">{footer}</p>
</div>
</body>
</html>
"""


def _render(
    *,
    outcome: str,         # "Confirmed" / "Rejected" / "Error"
    icon: str,              # ✓ / ✗ / ⚠
    cls: str,               # "ok" / "err"
    heading: str,
    body: str,
    footer: str = "You can close this tab.",
) -> HTMLResponse:
    html = _HTML_PAGE.format(
        outcome=outcome,
        icon=icon,
        cls=cls,
        heading=heading,
        body=body,
        footer=footer,
    )
    return HTMLResponse(content=html, status_code=200)


# =============================================================================
# Core finalize logic (shared by POST + GET)
# =============================================================================


def _finalize(request_id: str, decision: str, approver_email: str, notes: str) -> ApproveResponse:
    session = redis_client.read_approval_session(request_id)
    if session is None:
        raise HTTPException(status_code=404, detail="no pending approval session for this request_id")

    # Persist the human's decision in the audit log.
    trace_id = current_trace_id_hex() or ""
    audit.write_decision(
        request_id=request_id,
        agent_id=session.get("agent_id", ""),
        resource=session.get("resource", ""),
        action=session.get("action", ""),
        request_text=None,
        decision=decision,
        risk_score=float(session.get("risk_score", 0.0) or 0.0),
        semantic_flag=False,
        drift_flag=False,
        collusion_flag=False,
        opa_result="escalate",
        llm_called=False,
        approver_email=approver_email,
        scope=session.get("scope", {}),
        time_box_min=int(session.get("time_box_min", 60) or 60),
        otel_trace_id=trace_id,
    )
    # Publish to fabric.
    publisher.publish_decision(
        request_id=request_id,
        agent_id=session.get("agent_id", ""),
        decision=decision,
        risk_score=float(session.get("risk_score", 0.0) or 0.0),
        resource=session.get("resource", ""),
        action=session.get("action", ""),
        semantic_flag=False,
        drift_flag=False,
        collusion_flag=False,
        opa_result="escalate",
        llm_called=False,
        reasons=session.get("reasons", []) + [f"approver:{approver_email}", notes],
        approver_email=approver_email,
        otel_trace_id=trace_id,
    )
    # Update the session status.
    redis_client.update_approval_session(request_id, {
        "status": decision,
        "approver_email": approver_email,
        "notes": notes,
    })
    return ApproveResponse(
        request_id=request_id,
        decision=decision,
        scope=session.get("scope", {}),
        time_box_min=int(session.get("time_box_min", 60) or 60),
        otel_trace_id=trace_id,
    )


# =============================================================================
# POST endpoints (existing API-only flow, unchanged contract)
# =============================================================================


@router.post("/approve/{request_id}", response_model=ApproveResponse)
def approve(request_id: str, payload: ApproveRequest) -> ApproveResponse:
    return _finalize(request_id, "approve", payload.approver_email, payload.notes)


@router.post("/reject/{request_id}", response_model=ApproveResponse)
def reject(request_id: str, payload: RejectRequest) -> ApproveResponse:
    return _finalize(request_id, "block", payload.approver_email, payload.notes)


# =============================================================================
# GET endpoints (email-based flow, HMAC-signed tokens)
# =============================================================================


def _do_signed_decision(
    request_id: str,
    decision: str,
    token: str,
    exp: int,
) -> HTMLResponse:
    """Common logic for the GET /approve and /reject endpoints."""
    if not is_configured():
        log.warning("approval token validate called but TRYN_APPROVAL_SECRET not set")
        return _render(
            outcome="Error", icon="⚠", cls="err",
            heading="Approval system not configured",
            body="The server has TRYN_APPROVAL_SECRET unset, so signed approval links cannot be validated. "
                 "Contact your Tryn-Observed administrator.",
        )

    ok, reason = verify_approval_token(request_id, decision, token, exp)
    if not ok:
        log.info("approval token rejected: request_id=%s decision=%s reason=%s",
                 request_id, decision, reason)
        return _render(
            outcome="Error", icon="⚠", cls="err",
            heading="Invalid or expired approval link",
            body=f"This link is invalid (reason: <code>{reason}</code>). "
                 "Links expire 24 hours after the email was sent, and can only be used once. "
                 "If you need to decide on this request, check the Tryn-Observed dashboard.",
        )

    # Burn the token (single-use). If burn_token returns False, someone else
    # has already used this link — we must not double-finalize.
    if not burn_token(token, exp):
        log.info("approval token replay rejected: request_id=%s decision=%s",
                 request_id, decision)
        return _render(
            outcome="Error", icon="⚠", cls="err",
            heading="This approval link has already been used",
            body="Each approval link can only be used once. "
                 "If you need to change the decision, contact your Tryn-Observed administrator.",
        )

    # Validate the session still exists and is still pending.
    session = redis_client.read_approval_session(request_id)
    if session is None:
        return _render(
            outcome="Error", icon="⚠", cls="err",
            heading="Approval session has expired",
            body="The escalation window has already closed. "
                 "Check the Tryn-Observed dashboard for the current status.",
        )
    if session.get("status") != "pending":
        return _render(
            outcome="Error", icon="⚠", cls="err",
            heading="This request has already been decided",
            body=f"The current status is <code>{session.get('status')}</code> "
                 f"(decided by <code>{session.get('approver_email', 'unknown')}</code>).",
        )

    # We don't have an approver_email from the URL — use the agent's owner
    # if available, otherwise the first APPROVER_EMAILS entry, otherwise a
    # synthetic "email-link" tag so the audit log still has attribution.
    owner = session.get("owner_email") or ""
    if not owner:
        from gate.services.notifier import _approver_emails  # local import to avoid cycle
        seeds = _approver_emails()
        owner = seeds[0] if seeds else "email-link:unknown"
    approver_email = f"email-link:{owner}"

    try:
        resp = _finalize(request_id, decision, approver_email, notes="decided via email link")
    except HTTPException as exc:
        return _render(
            outcome="Error", icon="⚠", cls="err",
            heading="Decision could not be recorded",
            body=f"<code>{exc.detail}</code>",
        )

    if decision == "approve":
        return _render(
            outcome="Confirmed", icon="✓", cls="ok",
            heading="Request approved",
            body=f"Request <code>{request_id}</code> has been approved. "
                 f"The agent may now proceed with the requested action "
                 f"(<code>{session.get('resource')}</code>).",
        )
    return _render(
        outcome="Rejected", icon="✗", cls="err",
        heading="Request blocked",
        body=f"Request <code>{request_id}</code> has been blocked. "
             f"The agent has been notified that the action is not permitted.",
    )


@router.get("/approve/{request_id}", response_class=HTMLResponse)
def approve_via_email(
    request_id: str,
    token: str = Query(..., min_length=64, max_length=64),
    exp: int = Query(..., gt=0),
) -> HTMLResponse:
    return _do_signed_decision(request_id, "approve", token, exp)


@router.get("/reject/{request_id}", response_class=HTMLResponse)
def reject_via_email(
    request_id: str,
    token: str = Query(..., min_length=64, max_length=64),
    exp: int = Query(..., gt=0),
) -> HTMLResponse:
    return _do_signed_decision(request_id, "block", token, exp)

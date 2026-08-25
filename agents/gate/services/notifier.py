"""
Best-effort notification channels for Tryn-Gate (doc §4.3).

When a request escalates (MEDIUM risk), node_escalate calls
``notify_approval_needed()`` which fires Slack + email if the
corresponding env vars are set. Both channels swallow errors and log
warnings — per "don't make solutions fragile" rule.

The email body now contains two HMAC-signed deep links (Approve / Block)
so the recipient can decide from their mail client. The notifier reads:

  APPROVER_EMAILS         Comma-separated list of operator email addresses.
                          If unset, email notify is skipped (only Slack fires).
  TRYN_APPROVAL_SECRET    HMAC secret used to sign the approval links.
                          If unset, links are NOT embedded and the email
                          just describes the request.
  TRYN_PUBLIC_URL         Base URL for the signed links (default
                          "http://localhost"). Used as-is in the email —
                          make sure it points at the nginx ingress so the
                          recipient's browser can reach it.
  SMTP_HOST               SMTP server hostname. If unset, email is skipped.
  SMTP_PORT               (default 587)
  SMTP_USER, SMTP_PASSWORD  SMTP credentials.
  SMTP_FROM               "From" address (defaults to SMTP_USER).
  SMTP_TLS                "true" / "false" (default "true"). STARTTLS.

  SLACK_WEBHOOK_URL       Slack inbound webhook.

  NOTIFY_TIMEOUT_SECONDS  Per-channel HTTP/SMTP timeout (default 5).
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from typing import Any, Iterable, Optional

import httpx

from gate.services.approval_tokens import build_approval_url, is_configured as tokens_configured


log = logging.getLogger("gate.notifier")

DEFAULT_TIMEOUT_S = 5


# =============================================================================
# Config helpers
# =============================================================================


def _slack_webhook() -> Optional[str]:
    return os.environ.get("SLACK_WEBHOOK_URL", "").strip() or None


def _smtp_configured() -> bool:
    return bool(os.environ.get("SMTP_HOST", "").strip())


def _approver_emails() -> list[str]:
    """Return the list of approver emails from APPROVER_EMAILS (comma-separated).

    Returns [] if unset. Strips whitespace, drops empty entries, dedupes
    while preserving order.
    """
    raw = os.environ.get("APPROVER_EMAILS", "").strip()
    if not raw:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for piece in raw.split(","):
        e = piece.strip()
        if not e or e in seen:
            continue
        seen.add(e)
        out.append(e)
    return out


def _public_url() -> str:
    return os.environ.get("TRYN_PUBLIC_URL", "http://localhost").strip() or "http://localhost"


# =============================================================================
# Slack
# =============================================================================


def send_slack(
    *,
    title: str,
    body: str,
    fields: Optional[list[dict[str, Any]]] = None,
    webhook_url: Optional[str] = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> bool:
    """POST a Slack Block Kit message to a webhook URL. Returns True if sent.

    Best-effort: any error is logged and returns False. Never raises.
    """
    url = webhook_url or _slack_webhook()
    if not url:
        log.info("slack webhook not configured; skipping notification")
        return False
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": title[:150]}},
        {"type": "section", "text": {"type": "mrkdwn", "text": body[:2900]}},
    ]
    if fields:
        # Slack limits section fields to 10. Take first 10.
        blocks.append({
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*{k[:64]}*\n{v[:800]}"}
                for f in fields[:10]
                for k, v in (f.items() if isinstance(f, dict) else [])
            ],
        })
    payload = {"text": title[:150], "blocks": blocks}
    try:
        with httpx.Client(timeout=timeout_s) as client:
            r = client.post(url, json=payload)
        if r.status_code >= 400:
            log.warning("slack webhook returned HTTP %s: %s", r.status_code, r.text[:200])
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("slack webhook post failed: %r", exc)
        return False


# =============================================================================
# Email — plain text + simple HTML
# =============================================================================


def _format_email_plain(
    *,
    title: str,
    request_id: str,
    agent_id: str,
    resource: str,
    action: str,
    risk_score: float,
    reasons: list[str],
    approve_url: Optional[str],
    reject_url: Optional[str],
) -> str:
    lines = [
        title,
        "",
        f"Agent:     {agent_id}",
        f"Resource:  {resource}",
        f"Action:    {action}",
        f"Risk:      {risk_score:.2f}",
        f"Request:   {request_id}",
    ]
    if reasons:
        lines.append("Reasons:   " + ", ".join(reasons[:5]))
    lines.append("")
    if approve_url and reject_url:
        lines.append("Decide from this email by clicking one of the links below.")
        lines.append("(Links are single-use and expire in 24 hours.)")
        lines.append("")
        lines.append(f"  ✓ APPROVE: {approve_url}")
        lines.append(f"  ✗ BLOCK:   {reject_url}")
        lines.append("")
        lines.append("If neither link works (e.g. your mail client strips them),")
        lines.append("log in to the Tryn-Observed dashboard to decide.")
    else:
        lines.append("Signed approval links are unavailable on this server.")
        lines.append("Log in to the Tryn-Observed dashboard to decide.")
    return "\n".join(lines)


def _format_email_html(
    *,
    title: str,
    request_id: str,
    agent_id: str,
    resource: str,
    action: str,
    risk_score: float,
    reasons: list[str],
    approve_url: Optional[str],
    reject_url: Optional[str],
) -> str:
    reason_html = ""
    if reasons:
        reason_html = (
            "<tr><td style='padding:6px 12px;color:#888'>Reasons</td>"
            f"<td style='padding:6px 12px'>{', '.join(reasons[:5])}</td></tr>"
        )
    if approve_url and reject_url:
        actions = (
            "<tr><td colspan='2' style='padding:16px 12px 8px 12px'>"
            f"<a href='{approve_url}' style='background:#10b981;color:#fff;"
            "padding:8px 16px;border-radius:4px;text-decoration:none;"
            "margin-right:8px;font-weight:600'>✓ Approve</a>"
            f"<a href='{reject_url}' style='background:#ef4444;color:#fff;"
            "padding:8px 16px;border-radius:4px;text-decoration:none;"
            "font-weight:600'>✗ Block</a>"
            "</tr>"
            "<tr><td colspan='2' style='padding:0 12px 12px 12px;font-size:11px;color:#888'>"
            "Single-use links. Expire in 24 hours."
            "</td></tr>"
        )
    else:
        actions = (
            "<tr><td colspan='2' style='padding:16px 12px;color:#888'>"
            "Signed approval links are unavailable on this server. "
            "Log in to the Tryn-Observed dashboard to decide."
            "</td></tr>"
        )
    return (
        "<html><body style='font-family:-apple-system,BlinkMacSystemFont,"
        "'Segoe UI',sans-serif;background:#f4f4f7;margin:0;padding:0'>"
        "<table width='100%' cellpadding='0' cellspacing='0' border='0'>"
        "<tr><td align='center' style='padding:24px'>"
        "<table width='480' cellpadding='0' cellspacing='0' "
        "style='background:#fff;border-radius:8px;border:1px solid #e5e5ec'>"
        "<tr><td style='padding:20px;border-bottom:1px solid #e5e5ec'>"
        f"<h2 style='margin:0;font-size:16px;color:#111'>{title}</h2>"
        "</td></tr>"
        "<tr><td style='padding:8px 12px'>"
        "<table width='100%' cellpadding='0' cellspacing='0' "
        "style='font-size:13px;color:#333'>"
        f"<tr><td style='padding:6px 12px;color:#888'>Agent</td>"
        f"<td style='padding:6px 12px'><code>{agent_id}</code></td></tr>"
        f"<tr><td style='padding:6px 12px;color:#888'>Resource</td>"
        f"<td style='padding:6px 12px'><code>{resource}</code></td></tr>"
        f"<tr><td style='padding:6px 12px;color:#888'>Action</td>"
        f"<td style='padding:6px 12px'><code>{action}</code></td></tr>"
        f"<tr><td style='padding:6px 12px;color:#888'>Risk score</td>"
        f"<td style='padding:6px 12px'>{risk_score:.2f}</td></tr>"
        f"<tr><td style='padding:6px 12px;color:#888'>Request ID</td>"
        f"<td style='padding:6px 12px'><code>{request_id}</code></td></tr>"
        f"{reason_html}"
        f"{actions}"
        "</table></td></tr></table></td></tr></table></body></html>"
    )


def send_email(
    *,
    subject: str,
    body: str,
    recipients: Iterable[str],
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> bool:
    """Send a plain-text email via SMTP. Returns True if sent.

    Best-effort: any error is logged and returns False. Never raises.
    """
    if not _smtp_configured():
        log.info("SMTP not configured; skipping email")
        return False
    host = os.environ["SMTP_HOST"].strip()
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER", "").strip()
    pwd = os.environ.get("SMTP_PASSWORD", "")
    from_addr = os.environ.get("SMTP_FROM", user)
    use_tls = os.environ.get("SMTP_TLS", "true").lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = subject[:250]
    msg["From"] = from_addr
    msg["To"] = ", ".join(recipients)
    msg.set_content(body)

    try:
        if use_tls:
            context = ssl.create_default_context()
            with smtplib.SMTP(host, port, timeout=timeout_s) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                if user:
                    smtp.login(user, pwd)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=timeout_s) as smtp:
                if user:
                    smtp.login(user, pwd)
                smtp.send_message(msg)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("smtp send failed: %r", exc)
        return False


def send_approval_email(
    *,
    request_id: str,
    agent_id: str,
    resource: str,
    action: str,
    risk_score: float,
    reasons: list[str],
    base_url: str,
    recipients: Iterable[str],
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> bool:
    """Send a rich (plain + HTML) approval email with two signed links.

    Returns True if sent, False if SMTP is unconfigured / fails. Logs
    the warning but never raises. If the HMAC secret isn't set, the
    email is still sent but with no links (operator must use dashboard).
    """
    if not _smtp_configured():
        log.info("SMTP not configured; skipping approval email")
        return False

    approve_url = build_approval_url(base_url, request_id, "approve") if tokens_configured() else None
    reject_url = build_approval_url(base_url, request_id, "block") if tokens_configured() else None

    title = f"Tryn-Gate approval needed — {action} on {resource}"
    plain = _format_email_plain(
        title=title,
        request_id=request_id,
        agent_id=agent_id,
        resource=resource,
        action=action,
        risk_score=risk_score,
        reasons=reasons,
        approve_url=approve_url,
        reject_url=reject_url,
    )
    html = _format_email_html(
        title=title,
        request_id=request_id,
        agent_id=agent_id,
        resource=resource,
        action=action,
        risk_score=risk_score,
        reasons=reasons,
        approve_url=approve_url,
        reject_url=reject_url,
    )

    host = os.environ["SMTP_HOST"].strip()
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER", "").strip()
    pwd = os.environ.get("SMTP_PASSWORD", "")
    from_addr = os.environ.get("SMTP_FROM", user)
    use_tls = os.environ.get("SMTP_TLS", "true").lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = title[:250]
    msg["From"] = from_addr
    msg["To"] = ", ".join(recipients)
    msg.set_content(plain)
    msg.add_alternative(html, subtype="html")

    try:
        if use_tls:
            context = ssl.create_default_context()
            with smtplib.SMTP(host, port, timeout=timeout_s) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                if user:
                    smtp.login(user, pwd)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=timeout_s) as smtp:
                if user:
                    smtp.login(user, pwd)
                smtp.send_message(msg)
        log.info("approval email sent: request_id=%s recipients=%d links=%s",
                 request_id, len(list(recipients)),
                 "yes" if (approve_url and reject_url) else "no")
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("smtp send failed: %r", exc)
        return False


# =============================================================================
# High-level entry point called from node_escalate
# =============================================================================


def notify_approval_needed(
    *,
    request_id: str,
    agent_id: str,
    resource: str,
    action: str,
    risk_score: float,
    reasons: list[str],
    approver_email: Optional[str] = None,   # legacy single-recipient arg
    base_url: Optional[str] = None,         # passed by agent.py
) -> None:
    """High-level entry point called from node_escalate.

    Fires Slack (if configured) and email (if configured) to all addresses
    in APPROVER_EMAILS. Each channel's success/failure is logged but not
    raised — the escalation is recorded regardless of notify outcome.
    """
    title = f"Tryn-Gate approval needed — {action} on {resource}"
    body_lines = [
        f"*Agent:* `{agent_id}`",
        f"*Resource:* `{resource}`",
        f"*Action:* `{action}`",
        f"*Risk score:* {risk_score:.2f}",
        f"*Request ID:* `{request_id}`",
    ]
    if reasons:
        body_lines.append("*Reasons:* " + ", ".join(reasons[:5]))
    body = "\n".join(body_lines)

    fields = [
        {"Request ID": request_id},
        {"Agent": agent_id},
        {"Resource": resource},
        {"Action": action},
        {"Risk": f"{risk_score:.2f}"},
    ]

    send_slack(title=title, body=body, fields=fields)

    recipients = _approver_emails() or ([approver_email] if approver_email else [])
    if not recipients:
        log.info("no approver recipients configured (set APPROVER_EMAILS); skipping email")
        return

    send_approval_email(
        request_id=request_id,
        agent_id=agent_id,
        resource=resource,
        action=action,
        risk_score=risk_score,
        reasons=reasons,
        base_url=base_url or _public_url(),
        recipients=recipients,
    )
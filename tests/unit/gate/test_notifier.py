"""
Unit tests for agents/gate/services/notifier.py (doc §4.3).

Verifies:
  - send_slack POSTs the Block Kit payload to the webhook URL
  - send_slack no-ops and returns False when SLACK_WEBHOOK_URL is unset
  - send_slack swallows network errors and returns False (doesn't raise)
  - send_email returns False when SMTP_HOST is unset
  - notify_approval_needed composes a sensible title/body and dispatches
"""

from __future__ import annotations

from unittest.mock import patch, MagicMock

import pytest

import sys as _sys
_sys.path.insert(0, "agents/gate")
_sys.path.insert(0, "agents")

from gate.services import notifier  # noqa: E402


def test_send_slack_posts_block_kit_payload(monkeypatch):
    """send_slack POSTs a Slack-shaped JSON to the webhook URL."""
    captured: dict = {}

    def fake_post(self, url, json=None, **kwargs):
        captured["url"] = url
        captured["json"] = json
        r = MagicMock()
        r.status_code = 200
        r.text = "ok"
        return r

    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/X/Y")
    with patch("httpx.Client.post", new=fake_post):
        ok = notifier.send_slack(
            title="Test alert",
            body="*Agent:* a *Resource:* r",
            fields=[{"Key": "Value"}],
        )
    assert ok is True
    assert captured["url"] == "https://hooks.slack.test/X/Y"
    payload = captured["json"]
    assert payload["text"] == "Test alert"
    assert any(b.get("type") == "header" for b in payload["blocks"])
    assert any(b.get("type") == "section" for b in payload["blocks"])


def test_send_slack_no_webhook_noop(monkeypatch):
    """When SLACK_WEBHOOK_URL is unset, send_slack returns False without raising."""
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    ok = notifier.send_slack(title="t", body="b")
    assert ok is False


def test_send_slack_swallows_network_error(monkeypatch):
    """A network error must not propagate — return False and log warning."""
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/X/Y")

    def fake_post(self, url, json=None, **kwargs):
        raise ConnectionError("simulated network down")

    with patch("httpx.Client.post", new=fake_post):
        ok = notifier.send_slack(title="t", body="b")
    assert ok is False


def test_send_email_no_smtp_noop(monkeypatch):
    """When SMTP_HOST is unset, send_email returns False."""
    monkeypatch.delenv("SMTP_HOST", raising=False)
    ok = notifier.send_email(subject="s", body="b", recipients=["a@b.com"])
    assert ok is False


def test_notify_approval_needed_composes_correctly(monkeypatch):
    """notify_approval_needed dispatches to send_slack with the right title."""
    captured: dict = {}

    def fake_send_slack(*, title, body, fields=None, webhook_url=None, timeout_s=5.0):
        captured["title"] = title
        captured["body"] = body
        captured["fields"] = fields
        return True

    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/X/Y")
    with patch.object(notifier, "send_slack", side_effect=fake_send_slack):
        notifier.notify_approval_needed(
            request_id="req-1",
            agent_id="agent-x",
            resource="orders",
            action="read",
            risk_score=0.62,
            reasons=["opa_escalate", "semantic_low"],
        )
    assert "orders" in captured["title"]
    assert "read" in captured["title"]
    # agent_id surfaces in the body + fields, not the title.
    assert "agent-x" in captured["body"]
    assert "req-1" in captured["body"]
    assert any(f.get("Request ID") == "req-1" for f in captured["fields"])
    assert any(f.get("Agent") == "agent-x" for f in captured["fields"])

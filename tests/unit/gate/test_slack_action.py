"""
Unit tests for POST /gate/slack/action (doc §10.2).

Verifies:
  - Valid signature + timestamp accepted; finalize() called
  - Invalid signature → 401
  - Expired timestamp (>5 min old) → 401
  - Missing SLACK_SIGNING_SECRET → fail-open, accepts request (dev mode)

Slack signing: base string "v0:" + ts + ":" + body, HMAC-SHA256 with
the signing secret, prefix "v0=".
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient

import sys as _sys
# Route this test through the gate conftest's sys.path setup. The top
# conftest swaps sys.path per test module before import. We import the
# gate-side modules explicitly so the test module can resolve them.
_sys.path.insert(0, "agents/gate")
_sys.path.insert(0, "agents")

from gate.main import app  # noqa: E402

from gate.services import postgres, redis_client  # noqa: E402

client = TestClient(app)


def _sign(body_bytes: bytes, ts: str, secret: str) -> str:
    # Per Slack spec the base string uses the timestamp header *as received*.
    base = b"v0:" + ts.encode() + b":" + body_bytes
    return "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


def _seed_session(request_id: str) -> None:
    redis_client.create_approval_session(
        request_id=request_id,
        agent_id="test-agent",
        resource="orders",
        action="read",
        risk_score=0.55,
        reasons=["opa_escalate"],
        scope={"action": "read", "resource": "orders"},
        time_box_min=60,
    )


@pytest.fixture
def seeded_session():
    rid = str(uuid.uuid4())
    _seed_session(rid)
    yield rid
    # Clean up the approval session key.
    try:
        client_handle = redis_client._c()
        client_handle.delete(f"tryn:approval:{rid}")
    except Exception:
        pass


def test_slack_action_no_signing_secret_accepts(seeded_session, monkeypatch):
    """When SLACK_SIGNING_SECRET is unset, dev mode accepts the request."""
    monkeypatch.delenv("SLACK_SIGNING_SECRET", raising=False)
    body = {
        "type": "block_actions",
        "user": {"id": "U123", "username": "alice"},
        "actions": [{"action_id": "tryn_approve", "value": seeded_session}],
    }
    body_bytes = json.dumps(body).encode()
    resp = client.post("/gate/slack/action", content=body_bytes)
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True


def test_slack_action_valid_signature_accepts(seeded_session, monkeypatch):
    secret = "supersecret"
    monkeypatch.setenv("SLACK_SIGNING_SECRET", secret)
    body = {
        "type": "block_actions",
        "user": {"id": "U999", "username": "bob"},
        "actions": [{"action_id": "tryn_block", "value": seeded_session}],
    }
    body_bytes = json.dumps(body).encode()
    ts = str(int(time.time()))
    sig = _sign(body_bytes, ts, secret)
    resp = client.post(
        "/gate/slack/action",
        content=body_bytes,
        headers={
            "X-Slack-Signature": sig,
            "X-Slack-Request-Timestamp": ts,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert resp.json()["decision"] == "block"


def test_slack_action_bad_signature_rejected(seeded_session, monkeypatch):
    monkeypatch.setenv("SLACK_SIGNING_SECRET", "supersecret")
    body = {"actions": [{"action_id": "tryn_approve", "value": seeded_session}]}
    body_bytes = json.dumps(body).encode()
    ts = str(int(time.time()))
    # Wrong secret in the HMAC.
    sig = _sign(body_bytes, ts, "wrong-secret")
    resp = client.post(
        "/gate/slack/action",
        content=body_bytes,
        headers={"X-Slack-Signature": sig, "X-Slack-Request-Timestamp": ts},
    )
    assert resp.status_code == 401


def test_slack_action_expired_timestamp_rejected(seeded_session, monkeypatch):
    secret = "supersecret"
    monkeypatch.setenv("SLACK_SIGNING_SECRET", secret)
    body = {"actions": [{"action_id": "tryn_approve", "value": seeded_session}]}
    body_bytes = json.dumps(body).encode()
    # 6 minutes old — outside the 5-minute window.
    ts = str(int(time.time()) - 360)
    sig = _sign(body_bytes, ts, secret)
    resp = client.post(
        "/gate/slack/action",
        content=body_bytes,
        headers={"X-Slack-Signature": sig, "X-Slack-Request-Timestamp": ts},
    )
    assert resp.status_code == 401

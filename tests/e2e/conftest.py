"""
Shared fixtures for the Tryn-Observed E2E suite (spec §23).

The E2E suite runs against the **live stack** at the standard dev URLs:

  * Gate   — http://localhost:8000
  * Heal   — http://localhost:8001
  * UI     — http://localhost:3100

We never build or tear down services in E2E — the CI workflow brings
the stack up via ``scripts/verify-all-phases.sh`` first and only runs
these tests when the stack is confirmed healthy.

Every test gets:

  * an ``httpx.AsyncClient`` scoped to the test function;
  * the ``GATE`` and ``HEAL`` URLs as module-level constants;
  * a unique agent name to avoid cross-test interference.

Skip behaviour: if the stack is unreachable (e.g. the test is being
run on a host where docker is not running), the whole module is
skipped rather than failing.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import AsyncIterator

import httpx
import pytest


GATE = os.environ.get("TRYN_GATE_URL", "http://127.0.0.1:8000")
HEAL = os.environ.get("TRYN_HEAL_URL", "http://127.0.0.1:8001")
UI = os.environ.get("TRYN_UI_URL", "http://127.0.0.1:3100")
WEBHOOK_SECRET = os.environ.get("TRYN_WEBHOOK_SECRET", "tryn-dev-webhook-secret")


def _reachable(url: str, timeout: float = 2.0) -> bool:
    """Return True if ``url`` returns a non-error HTTP response quickly."""
    try:
        r = httpx.get(url, timeout=timeout, follow_redirects=True)
        return r.status_code < 500
    except httpx.HTTPError:
        return False


# Module-level skip: if either Gate or Heal is unreachable, skip every
# test in the module. This lets the suite be safe to run in environments
# that don't have the stack up (CI on feature branches, dev hosts).
_gate_up = _reachable(f"{GATE}/gate/health")
_heal_up = _reachable(f"{HEAL}/heal/health")

pytestmark = pytest.mark.skipif(
    not (_gate_up and _heal_up),
    reason=f"stack not reachable (gate={_gate_up}, heal={_heal_up}); run scripts/verify-all-phases.sh first",
)


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    """An httpx.AsyncClient scoped to a single test."""
    async with httpx.AsyncClient(timeout=30.0) as c:
        yield c


@pytest.fixture
def unique_agent_name() -> str:
    """A UUID-suffixed name for the test agent. Keeps tests independent."""
    return f"e2e-agent-{uuid.uuid4().hex[:12]}"


@pytest.fixture
async def registered_agent(client: httpx.AsyncClient, unique_agent_name: str) -> dict:
    """Register an agent and return its profile + ids."""
    resp = await client.post(
        f"{GATE}/gate/agents/register",
        json={
            "name": unique_agent_name,
            "owner_email": "e2e@tryn.local",
            "purpose_text": "Read customer order status for support queries.",
            "allowed_resources": ["orders", "shipping_status"],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return {"agent_id": body["agent_id"], "purpose_vector_id": body["purpose_vector_id"]}

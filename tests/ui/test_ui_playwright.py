"""
Playwright-based UI tests for Tryn-Observed (spec §19/§23).

These tests drive the React control plane at http://localhost:3100 and
verify the five screens described in the master doc:
  1. Agent Registry
  2. Approval Queue
  3. Pipeline Graph (Heal)
  4. Model Config
  5. Audit Log

The tests use the ``playwright`` Python client and are gated on:
  * the UI being reachable at localhost:3100;
  * a Chromium browser being installed (``playwright install chromium``).

Run with:
    pip install playwright pytest-playwright
    playwright install chromium
    pytest tests/ui/ -v --headed   # use --headed for visible browser
"""

from __future__ import annotations

import socket

import pytest

from tests.e2e.conftest import UI


def _ui_reachable() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 3100), timeout=2.0):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not _ui_reachable(),
    reason="UI not reachable at http://127.0.0.1:3100",
)


# Fixture: the Playwright sync API gives us a browser context per test.
# We import lazily so the module loads even when playwright isn't
# installed.
@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("playwright not installed. pip install playwright && playwright install chromium")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    """A single page per test, isolated context."""
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    yield page
    context.close()


# ---------------------------------------------------------------------------
# 1. Agent Registry
# ---------------------------------------------------------------------------

def test_agent_registry_loads(page):
    """`/agents` shows the registered-agent page."""
    page.goto(f"{UI}/agents", wait_until="domcontentloaded")
    # The route renders an h1 or similar heading — we look for any
    # element that says "agents" / "registry" / "agent".
    page.wait_for_load_state("networkidle", timeout=10000)
    content = page.content().lower()
    assert "agent" in content, "agents page does not mention 'agent'"


# ---------------------------------------------------------------------------
# 2. Approval Queue
# ---------------------------------------------------------------------------

def test_approval_queue_loads(page):
    """`/approvals` shows the escalations queue."""
    page.goto(f"{UI}/approvals", wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=10000)
    content = page.content().lower()
    # The route renders something like "approvals" or "queue".
    assert "approval" in content or "queue" in content or "pending" in content, \
        "approvals page does not mention approvals/queue/pending"


# ---------------------------------------------------------------------------
# 3. Pipeline Graph
# ---------------------------------------------------------------------------

def test_pipeline_graph_loads(page):
    """`/graph` renders the dependency graph."""
    page.goto(f"{UI}/graph", wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=10000)
    # The graph route renders a React Flow canvas (svg) or a card.
    has_svg = page.locator("svg").count() > 0
    has_text = "graph" in page.content().lower() or "pipeline" in page.content().lower()
    assert has_svg or has_text, "graph page has no svg and no 'graph'/'pipeline' text"


# ---------------------------------------------------------------------------
# 4. Model Config
# ---------------------------------------------------------------------------

def test_model_config_loads(page):
    """`/config.model` renders the LLM provider config form."""
    page.goto(f"{UI}/config/model", wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=10000)
    content = page.content().lower()
    assert "model" in content or "provider" in content or "litellm" in content, \
        "config.model page has no model/provider text"


# ---------------------------------------------------------------------------
# 5. Audit Log
# ---------------------------------------------------------------------------

def test_audit_log_loads(page):
    """`/audit` renders the audit log search."""
    page.goto(f"{UI}/audit", wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=10000)
    content = page.content().lower()
    assert "audit" in content or "decision" in content or "log" in content, \
        "audit page has no audit/decision/log text"


# ---------------------------------------------------------------------------
# 6. Healing route (extra: heal's own status page)
# ---------------------------------------------------------------------------

def test_healing_route_loads(page):
    """`/healing` shows the active / recent healings."""
    page.goto(f"{UI}/healing", wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=10000)
    content = page.content().lower()
    assert "healing" in content or "pipeline" in content, \
        "healing page has no healing/pipeline text"

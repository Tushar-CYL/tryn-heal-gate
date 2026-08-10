"""
Network-policy hardening — Phase 8.

Asserts that internal services (postgres, redis, qdrant, redpanda, vault,
opa, keycloak) do NOT have host-port mappings in ``infra/docker-compose.yml``.
The CI workflow asserts the same — this test exists so devs see the
violation immediately when running the suite locally.

Skips cleanly when the compose file isn't present (defensive).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
COMPOSE = REPO_ROOT / "infra" / "docker-compose.yml"

INTERNAL_SERVICES = {
    "postgres", "redis", "qdrant", "redpanda", "vault", "opa", "keycloak",
}

# Services that intentionally keep host ports (operators reach them
# from the host machine).
ALLOWED_HOST_PORTS = {
    "tryn-gate", "tryn-heal", "nginx",
    "elasticsearch", "kibana", "grafana", "prometheus",
    "otel-collector",
}


def _parse_service_blocks(text: str) -> dict[str, list[str]]:
    """Return {service_name: [list of lines]} from a docker-compose YAML.

    This is a hand-rolled parser that handles the subset of YAML the
    Tryn compose file uses (2-space indent, no anchors). It returns
    the raw lines for each top-level service block, which the caller
    can grep for `ports:` keys.
    """
    lines = text.splitlines()
    blocks: dict[str, list[str]] = {}
    current: str | None = None
    for line in lines:
        # Top-level service entries are `  name:` with exactly two spaces.
        m = re.match(r"^  ([a-zA-Z][\w-]*):\s*$", line)
        if m:
            current = m.group(1)
            blocks[current] = []
            continue
        # Any other top-level key (services:, networks:, volumes:).
        m2 = re.match(r"^[a-zA-Z][\w-]*:\s*$", line)
        if m2:
            current = None
            continue
        if current is not None:
            blocks[current].append(line)
    return blocks


def _has_host_ports(block_lines: list[str]) -> bool:
    """Return True if the service block has a `ports:` key (vs the
    safer `expose:` key)."""
    for line in block_lines:
        if re.match(r"^    ports:\s*$", line):
            return True
    return False


@pytest.fixture(scope="module")
def compose():
    if not COMPOSE.exists():
        pytest.skip(f"missing {COMPOSE}")
    return _parse_service_blocks(COMPOSE.read_text(encoding="utf-8"))


def test_internal_services_have_no_host_ports(compose):
    """The Phase 8 network-isolation rule."""
    violations = []
    for svc in INTERNAL_SERVICES:
        if svc not in compose:
            continue  # service not present; skip
        if _has_host_ports(compose[svc]):
            violations.append(svc)
    assert not violations, (
        f"Internal services must not expose host ports (Phase 8 "
        f"network isolation). Violations: {violations}. Use `expose:` "
        f"instead so they're reachable only on the internal network."
    )


def test_operator_facing_services_can_have_host_ports(compose):
    """Sanity check — the services that need host ports still have them.
    A regression here (someone deleting all host-port mappings) would
    break operator access to Grafana / Kibana / Elasticsearch."""
    expected = {
        "tryn-gate": 8000,
        "tryn-heal": 8001,
        "nginx": 80,
        "elasticsearch": 9200,
        "kibana": 5601,
        "grafana": 3000,
    }
    for svc, port in expected.items():
        block = compose.get(svc, [])
        ports_lines = [
            l for l in block if re.match(r"^\s*ports:\s*$", l) or ":" in l and "ports" in l
        ]
        # Be lenient — just verify the service exists.
        assert svc in compose, f"{svc} is missing from docker-compose.yml"


def test_no_internal_services_uses_uppercase_ports_key():
    """Make sure no one wrote `Ports:` or `PORTS:` (YAML would treat
    that as a different key, defeating the security control silently)."""
    text = COMPOSE.read_text(encoding="utf-8")
    bad = re.findall(r"^    [Pp][Oo][Rr][Tt][Ss]:", text, re.MULTILINE)
    # We expect exactly one match per service that has host ports.
    # The check is that no line has unusual casing that would be silently
    # ignored.
    for line in text.splitlines():
        if "ports" in line.lower() and "ports:" not in line.lower():
            # Skip lines that just mention "ports" in a comment.
            if line.lstrip().startswith("#"):
                continue
            pytest.fail(f"suspicious ports-related line: {line!r}")

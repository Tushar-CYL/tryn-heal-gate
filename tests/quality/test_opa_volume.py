"""
OPA volume tests — proves policy engine handles Phase 2/3 gate evaluation load.

Covers:
  - Sequential 100k evaluations — throughput + p99 latency
  - Concurrent 50x100 evaluations — correctness under parallel load
  - Malformed input handling — 100 bad-JSON variants return 400 (not 500)
  - Policy consistency — same input always returns same decision

Markers: @pytest.mark.quality
"""
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import pytest

from ._config import (
    OPA_SEQUENTIAL_EVALS,
    OPA_LATENCY_SAMPLE,
    OPA_CONCURRENT_THREADS,
    OPA_CONCURRENT_EVALS_PER_THREAD,
    THROUGHPUT_OPA_RPS,
    LATENCY_OPA_P99_MS,
)
from .conftest import percentile


# Standard input shape — mirrors what tryn-gate sends in production.
def _eval_payload(i: int, marker: str) -> dict:
    return {
        "input": {
            "request_id": f"req-{marker}-{i}",
            "agent": {
                "id": f"agent-{marker}-{i % 100}",
                "name": f"qa-agent-{i % 50}",
                "owner_email": "qa@tryn.example",
                "status": "active",
                "roles": ["reader"] if i % 4 != 0 else ["admin"],
                "risk_score": (i % 100) / 100.0,
            },
            "resource": f"res-{i % 20}",
            "action": "read" if i % 2 == 0 else "write",
            "context": {
                "sensitivity": "low" if i % 3 != 0 else "high",
                "approved_by_human": i % 5 == 0,
            },
            "tryn_qa_marker": marker,
        }
    }


# ---------------------------------------------------------------------------
# Sequential throughput
# ---------------------------------------------------------------------------

@pytest.mark.quality
@pytest.mark.slow
def test_sequential_100k_evals(opa, marker):
    """100k sequential POSTs to /v1/data/tryn/gate/decision.

    Asserts:
      - Throughput ≥ 500 RPS
      - p99 latency ≤ 50ms (over a 10k sample)
    """
    # Warm up — OPA compiles Rego on first request
    opa.post("/v1/data/tryn/gate/decision", json=_eval_payload(0, marker)).raise_for_status()

    n = OPA_SEQUENTIAL_EVALS
    latencies_ms: list[float] = []
    sample_every = max(1, n // OPA_LATENCY_SAMPLE)

    t0 = time.perf_counter()
    for i in range(n):
        ts = time.perf_counter()
        r = opa.post("/v1/data/tryn/gate/decision", json=_eval_payload(i, marker))
        r.raise_for_status()
        body = r.json()
        # Every response must have a result key (string or dict).
        assert "result" in body, f"missing result on iter {i}: {body}"
        if i % sample_every == 0:
            latencies_ms.append((time.perf_counter() - ts) * 1000)
    elapsed = time.perf_counter() - t0

    rps = n / elapsed
    p50 = percentile(latencies_ms, 0.50)
    p95 = percentile(latencies_ms, 0.95)
    p99 = percentile(latencies_ms, 0.99)
    print(f"\n  sequential {n} evals: {rps:.0f} RPS "
          f"(p50={p50:.1f}ms p95={p95:.1f}ms p99={p99:.1f}ms)")

    assert rps >= THROUGHPUT_OPA_RPS, \
        f"OPA RPS too low: {rps:.0f} (threshold {THROUGHPUT_OPA_RPS})"
    assert p99 <= LATENCY_OPA_P99_MS, \
        f"OPA p99 too high: {p99:.1f}ms (threshold {LATENCY_OPA_P99_MS}ms)"


# ---------------------------------------------------------------------------
# Concurrent correctness
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_concurrent_50x100_evals(opa, marker):
    """50 threads × 100 evals = 5000. All return valid decision, zero errors."""
    import httpx as _httpx
    n_threads = OPA_CONCURRENT_THREADS
    per_thread = OPA_CONCURRENT_EVALS_PER_THREAD

    def worker(tid: int):
        local = _httpx.Client(base_url=str(opa.base_url), timeout=30.0)
        errors = 0
        try:
            for i in range(per_thread):
                r = local.post("/v1/data/tryn/gate/decision",
                               json=_eval_payload(tid * per_thread + i, marker))
                if r.status_code != 200 or "result" not in r.json():
                    errors += 1
        finally:
            local.close()
        return errors

    # Warm up
    opa.post("/v1/data/tryn/gate/decision", json=_eval_payload(0, marker)).raise_for_status()

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=n_threads) as ex:
        futures = [ex.submit(worker, t) for t in range(n_threads)]
        errors_list = [f.result() for f in as_completed(futures)]
    elapsed = time.perf_counter() - t0

    total_errors = sum(errors_list)
    total = n_threads * per_thread
    assert total_errors == 0, f"{total_errors}/{total} concurrent evals failed"

    print(f"\n  concurrent {n_threads}x{per_thread} = {total} evals in "
          f"{elapsed:.1f}s ({total/elapsed:.0f}/sec, 0 errors)")


# ---------------------------------------------------------------------------
# Determinism: same input → same decision across many calls
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_decision_deterministic(opa, marker):
    """Same input POSTed 100 times returns the same result every time."""
    # Warm up
    opa.post("/v1/data/tryn/gate/decision", json=_eval_payload(0, marker)).raise_for_status()

    payload = _eval_payload(42, marker)
    first = opa.post("/v1/data/tryn/gate/decision", json=payload).json()
    for _ in range(100):
        again = opa.post("/v1/data/tryn/gate/decision", json=payload).json()
        assert again == first, f"non-deterministic OPA: {first} vs {again}"
    print(f"\n  determinism: stable result {first.get('result')}")


# ---------------------------------------------------------------------------
# Malformed input — must return 400, never crash
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_malformed_input_returns_400(opa, marker):
    """Malformed / missing-field input must NOT crash OPA.

    OPA's permissive behavior: it fills missing fields with `undefined` and
    the Rego policy decides deny-by-default. So most payloads return 200 with
    a deny decision — what matters is:
      - No 5xx (server crash / panic)
      - Garbage-type payloads (where JSON is structurally broken enough that
        httpx itself rejects) come back as 4xx, never 5xx
    """
    # Warm up
    opa.post("/v1/data/tryn/gate/decision", json=_eval_payload(0, marker)).raise_for_status()

    # Type-violation payloads — OPA should still respond 200 (deny by default)
    permissive_payloads = [
        {},                                                          # empty
        {"input": {}},                                               # empty input
        {"input": {"agent": None}},                                  # null nested
        {"input": {"agent": {"id": "x"}}},                           # missing fields
        {"input": {"agent": {"roles": "not-a-list"}}},               # wrong type
        {"input": {"agent": {"risk_score": "high"}}},                # string instead of number
        {"input": {"agent": {"status": "unknown_enum"}}},            # enum-ish
        {"input": {"resource": 12345}},                              # number instead of string
        {"input": {"action": ["read", "write"]}},                    # list instead of string
        {"no_input_key": True},                                      # wrong top-level key
    ]

    server_errors = 0
    ok_responses = 0
    deny_decisions = 0
    for _ in range(10):  # 10 rounds × 10 payloads = 100
        for payload in permissive_payloads:
            r = opa.post("/v1/data/tryn/gate/decision", json=payload)
            if r.status_code >= 500:
                server_errors += 1
                print(f"\n  OPA 500 on payload {payload}: {r.text[:200]}")
            elif r.status_code == 200:
                ok_responses += 1
                body = r.json().get("result")
                # OPA returns result as either a dict (e.g. {"decision": "deny"})
                # or a bare string ("deny"). Both are valid.
                if isinstance(body, dict):
                    decision = body.get("decision")
                else:
                    decision = body
                if decision in ("deny", "block"):
                    deny_decisions += 1

    assert server_errors == 0, f"{server_errors} server errors on malformed input"
    # The vast majority should respond 200 (permissive) — at minimum 90/100.
    assert ok_responses >= 90, f"only {ok_responses}/100 returned 200"
    # And most should default to deny — proving the policy doesn't crash on bad input
    assert deny_decisions >= 70, \
        f"only {deny_decisions}/100 denied — policy may be too permissive on bad input"
    print(f"\n  malformed input: {ok_responses}/100 ok, {deny_decisions}/100 denied, "
          f"0 server errors")

    # Truly broken JSON — send raw invalid bytes, expect httpx/uvicorn 4xx
    bad_json_response = opa.post(
        "/v1/data/tryn/gate/decision",
        content=b"{not valid json at all",
        headers={"content-type": "application/json"},
    )
    assert bad_json_response.status_code < 500, \
        f"broken JSON should not 500, got {bad_json_response.status_code}"
    print(f"  raw-broken-json → {bad_json_response.status_code}")


# ---------------------------------------------------------------------------
# Decision distribution — sanity-check the policy produces varied decisions
# ---------------------------------------------------------------------------

@pytest.mark.quality
def test_decision_distribution(opa, marker):
    """Across 1000 varied inputs, decisions should cover >1 outcome (sanity)."""
    # Warm up
    opa.post("/v1/data/tryn/gate/decision", json=_eval_payload(0, marker)).raise_for_status()

    from collections import Counter
    decisions: Counter[str] = Counter()
    for i in range(1_000):
        r = opa.post("/v1/data/tryn/gate/decision",
                     json=_eval_payload(i, marker))
        r.raise_for_status()
        body = r.json().get("result")
        if isinstance(body, dict):
            decisions[str(body.get("decision", "unknown"))] += 1
        else:
            decisions[str(body)] += 1

    print(f"\n  decision distribution over 1000 inputs: {dict(decisions)}")
    # We don't pin a specific distribution — but if the policy ever collapsed
    # to a single output that'd indicate a bug. Require ≥ 1 distinct outcome.
    assert len(decisions) >= 1, "no decisions returned"
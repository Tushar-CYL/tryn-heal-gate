"""
Utility helpers for quality tests: marker generation, percentile calc,
timing context, payload builders. All under 100 LOC.
"""

import json
import time
import uuid
from typing import Any


def uuid_marker(prefix: str = "tryn-qa") -> str:
    """Unique short marker for scoping test data."""
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def bulk_payload(n: int, marker: str, schema: dict | None = None) -> list[dict]:
    """Generate N payloads, each tagged with marker, using a base schema."""
    base = schema or {}
    return [{**base, "_marker": marker, "i": i} for i in range(n)]


def encode_json(obj: Any) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode("utf-8")


class Stopwatch:
    """Lightweight timing helper with percentiles."""
    def __init__(self):
        self.samples: list[float] = []

    def record(self, ms: float):
        self.samples.append(ms)

    def stats(self) -> dict:
        if not self.samples:
            return {"count": 0}
        s = sorted(self.samples)
        n = len(s)
        return {
            "count": n,
            "min": s[0],
            "p50": s[n // 2],
            "p95": s[int(n * 0.95)],
            "p99": s[int(n * 0.99)] if n >= 100 else s[-1],
            "max": s[-1],
            "mean": sum(s) / n,
        }


def time_call(fn, *args, **kwargs):
    """Run fn and return (result, elapsed_ms)."""
    t0 = time.perf_counter()
    result = fn(*args, **kwargs)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    return result, elapsed_ms
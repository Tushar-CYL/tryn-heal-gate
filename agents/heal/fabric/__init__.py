"""Redpanda (Kafka) publisher + consumer for Tryn-Heal.

Submodules are imported lazily — `from fabric import publisher` and
`from fabric.publisher import ...` both work, but importing this package
does not pull in confluent_kafka until the first publisher/consumer call.
This keeps the agent module importable in environments where the
confluent_kafka native DLL is unavailable (e.g. locked-down dev hosts).
"""
from __future__ import annotations


def __getattr__(name: str):  # PEP 562 — lazy submodule attribute access
    if name in ("publisher", "consumer", "signal_state", "signal_handlers", "consumer_loop"):
        import importlib
        mod = importlib.import_module(f".{name}", __name__)
        globals()[name] = mod
        return mod
    raise AttributeError(f"module 'fabric' has no attribute {name!r}")


__all__ = ["publisher", "consumer", "signal_state", "signal_handlers", "consumer_loop"]

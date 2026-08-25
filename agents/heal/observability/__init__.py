"""
OpenTelemetry tracing for Tryn-Heal.

Each LangGraph node records its own span. The trace ID is captured per-healing
and persisted to the healing_records row + embedded into every emitted fabric
event, so cross-agent signals in Phase 4 can be correlated with traces.
"""

from __future__ import annotations

import logging
import os
import threading

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from heal.config import SETTINGS


log = logging.getLogger("heal.otel")

_INITIALIZED = False
_LOCK = threading.Lock()


def init_tracing() -> None:
    global _INITIALIZED
    if _INITIALIZED:
        return
    with _LOCK:
        if _INITIALIZED:
            return
        try:
            resource = Resource.create({"service.name": SETTINGS.otel_service_name})
            provider = TracerProvider(resource=resource)
            # TLS to the collector is off by default (dev collector has no
            # cert); production sets OTEL_EXPORTER_OTLP_INSECURE=false and
            # terminates TLS at the collector.
            insecure = os.environ.get("OTEL_EXPORTER_OTLP_INSECURE", "true").lower() == "true"
            exporter = OTLPSpanExporter(
                endpoint=os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", SETTINGS.otel_endpoint),
                insecure=insecure,
            )
            provider.add_span_processor(BatchSpanProcessor(exporter))
            trace.set_tracer_provider(provider)
            _INITIALIZED = True
            log.info("OTel tracing initialized, exporting to %s", SETTINGS.otel_endpoint)
        except Exception as exc:  # noqa: BLE001
            log.warning("OTel init failed: %r — tracing disabled", exc)


def get_tracer():
    if not _INITIALIZED:
        init_tracing()
    return trace.get_tracer("tryn-heal")


def current_trace_id_hex() -> str | None:
    span = trace.get_current_span()
    if span is None:
        return None
    ctx = span.get_span_context()
    if not ctx or not ctx.is_valid:
        return None
    return format(ctx.trace_id, "032x")

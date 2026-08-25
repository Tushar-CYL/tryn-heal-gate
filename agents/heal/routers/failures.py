"""Failure webhook router for Tryn-Heal (doc §10.3)."""

from __future__ import annotations

import logging
import threading
import time
import uuid

from fastapi import APIRouter, BackgroundTasks

from heal.agent import invoke as graph_invoke
from heal.schemas import FailureAck, FailureEvent


log = logging.getLogger("heal.routers.failures")

router = APIRouter(tags=["failures"])


def _run_graph(healing_id: str, initial: dict) -> None:
    """Background wrapper: catch any exception so a failed cycle never crashes the worker."""
    try:
        graph_invoke(initial)
    except Exception as exc:  # noqa: BLE001
        log.exception("healing %s crashed: %r", healing_id, exc)


@router.post("/heal/failures", response_model=FailureAck)
def receive_failure(event: FailureEvent, bg: BackgroundTasks) -> FailureAck:
    """Receive a failure event, kick off the LangGraph healing in the background."""
    healing_id = str(uuid.uuid4())
    initial = {
        "healing_id": healing_id,
        "component_id": event.component_id,
        "pipeline_id": event.pipeline_id,
        "error_message": event.error_message,
        "error_class": event.error_class,
        "timestamp": event.timestamp or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "metadata": event.metadata,
    }
    # Stash initial state for status lookups BEFORE handing to the background.
    from heal.services import postgres as _pg
    _pg.set_status(healing_id, {
        "healing_id": healing_id,
        "component_id": event.component_id,
        "pipeline_id": event.pipeline_id,
        "stage": "received",
        "decision": None,
        "started_at": time.time(),
        "updated_at": time.time(),
    })
    bg.add_task(_run_graph, healing_id, initial)
    return FailureAck(healing_id=healing_id, component_id=event.component_id)

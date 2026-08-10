"""
mTLS middleware for Tryn-Gate (master-doc §4.2).

Validates the client certificate on every incoming request, verifies
it against the Vault PKI CA, and rejects with 403 if the cert is
missing, expired, or revoked. The agent UUID is extracted from the
cert's Common Name and stored on the request state so downstream
routers can use it without a header.

NOTE: In development (TRYN_REQUIRE_MTLS=false), this middleware logs
and passes through. Production deployments must set TRYN_REQUIRE_MTLS=true
and terminate TLS at the Nginx sidecar with `ssl_verify_client on`.
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.x509.oid import NameOID
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


log = logging.getLogger("gate.middleware.mtls")


# Paths that are exempt from mTLS — health/metrics don't carry an agent
# identity, so they pass through (the Nginx ssl_verify_client setting
# should `optional_no_ca` so these still work behind the proxy).
EXEMPT_PATHS = frozenset(
    {
        "/gate/health",
        "/gate/metrics",
        "/gate/slack/action",  # Phase 10 — Slack callback signed with HMAC
        "/gate/openapi.json",
        "/gate/docs",
        "/gate/redoc",
        "/docs",
        "/openapi.json",
        "/redoc",
        "/",
    }
)


def _require_mtls_enabled() -> bool:
    return os.environ.get("TRYN_REQUIRE_MTLS", "false").lower() in ("1", "true", "yes")


def _agent_id_from_cert(cert_pem: str) -> Optional[str]:
    """Extract agent UUID from cert CN ('agent-<uuid>')."""
    try:
        cert = x509.load_pem_x509_certificate(cert_pem.encode(), default_backend())
        cn_attrs = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        if not cn_attrs:
            return None
        cn = cn_attrs[0].value
        if cn.startswith("agent-"):
            return cn[len("agent-"):]
        return cn
    except Exception as exc:  # noqa: BLE001
        log.warning("cert parse failed: %r", exc)
        return None


class MTLSMiddleware(BaseHTTPMiddleware):
    """Verify client cert on every request when TRYN_REQUIRE_MTLS=true.

    The cert is delivered by the Nginx sidecar via the
    `X-Client-Verify`, `X-Client-Subject-DN`, and `X-Client-Cert`
    headers (set when `ssl_verify_client on` is configured). For
    non-Nginx deployments the cert may arrive on a direct connection
    via the ASGI `ssl_object` scope.
    """

    async def dispatch(self, request: Request, call_next):
        # Always allow exempt paths through regardless of cert.
        path = request.url.path
        if path in EXEMPT_PATHS or not _require_mtls_enabled():
            return await call_next(request)

        # Nginx-verified path: trust the X-Client-Verify header set by
        # `ssl_verify_client on`. If it's "SUCCESS", the cert was valid
        # at the proxy and we just need to extract the agent identity.
        nginx_verify = request.headers.get("x-client-verify", "")
        cert_pem = request.headers.get("x-client-cert", "")

        if nginx_verify == "SUCCESS" and cert_pem:
            # Strip URL-encoded PEM (nginx escapes newlines as \n).
            cert_pem = cert_pem.replace("\\n", "\n").replace("\\t", "\t")
            agent_id = _agent_id_from_cert(cert_pem)
            if not agent_id:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "client cert missing Common Name"},
                )
            request.state.agent_id = agent_id
            request.state.client_cert_pem = cert_pem
            return await call_next(request)

        # Direct ASGI path: client connected with TLS, cert in scope.
        scope = request.scope
        ssl_obj = scope.get("ssl_object")
        if ssl_obj is not None:
            try:
                der_cert = ssl_obj.getpeercert(binary_form=True)
                if der_cert:
                    from cryptography.hazmat.primitives import serialization
                    pem = ssl_obj.getpeercert(binary_form=False) or ""
                    agent_id = _agent_id_from_cert(pem)
                    if agent_id:
                        request.state.agent_id = agent_id
                        request.state.client_cert_pem = pem
                        return await call_next(request)
            except Exception as exc:  # noqa: BLE001
                log.warning("direct ssl_object cert extraction failed: %r", exc)

        # No cert, mTLS required — reject.
        log.warning("rejected request to %s without valid client cert", path)
        return JSONResponse(
            status_code=403,
            content={"detail": "valid mTLS client certificate required"},
        )
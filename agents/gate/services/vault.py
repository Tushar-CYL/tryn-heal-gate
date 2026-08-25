"""
Vault client for Tryn-Gate.

Phase 8: AppRole + KV v2 + PKI (client cert issuance for agent mTLS).
The PKI methods below are the wire-up for master-doc §4.2 — every
company agent authenticates to Gate with a 90-day mTLS cert issued by
the Vault PKI engine rather than a Bearer token.
"""

from __future__ import annotations

import base64
import logging
import os
import uuid
from typing import Optional

import hvac

from gate.config import SETTINGS


log = logging.getLogger("gate.vault")


_CLIENT: Optional[hvac.Client] = None

# Vault PKI configuration. Defaults match what scripts/init-vault.sh
# provisions in dev; production overrides via env.
PKI_MOUNT = os.getenv("VAULT_PKI_MOUNT", "pki")
PKI_ROLE = os.getenv("VAULT_PKI_ROLE", "tryn-agent")
PKI_ISSUER_REF = os.getenv("VAULT_PKI_ISSUER_REF", "default")
PKI_TTL = os.getenv("VAULT_PKI_TTL", "90d")


_CLIENT: Optional[hvac.Client] = None


def get_client() -> hvac.Client:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = hvac.Client(
            url=SETTINGS.vault_url,
            token=SETTINGS.vault_token,
        )
    return _CLIENT


def health_check() -> bool:
    try:
        return bool(get_client().sys.is_initialized() and not get_client().sys.is_sealed())
    except Exception as exc:  # noqa: BLE001
        log.warning("vault health check failed: %r", exc)
        return False


def read_secret(path: str, key: str = "value") -> Optional[str]:
    """Read a KV-v2 secret. Returns None if missing or vault unreachable."""
    try:
        client = get_client()
        resp = client.secrets.kv.v2.read_secret_version(path=path, raise_on_deleted_version=True)
        return resp["data"]["data"].get(key)
    except Exception as exc:  # noqa: BLE001
        log.warning("vault read_secret(%s) failed: %r", path, exc)
        return None


# ---------------------------------------------------------------------------
# PKI — agent client certificate issuance for mTLS (master-doc §4.2)
# ---------------------------------------------------------------------------


def ensure_pki_engine() -> bool:
    """Idempotently enable the PKI secrets engine and tune CAs.

    Called by `tryn start` on first run. Safe to call repeatedly.
    Returns True if PKI is ready, False on unrecoverable error.
    """
    try:
        client = get_client()
        # Enable PKI engine if not already mounted.
        try:
            client.sys.read_mount_configuration(path=PKI_MOUNT)
        except Exception:  # noqa: BLE001
            client.sys.enable_secrets_engine(
                backend_type="pki",
                path=PKI_MOUNT,
                description="Tryn agent client certificates (mTLS)",
                config={"max_lease_ttl": "87600h"},
            )
            log.info("enabled Vault PKI at %s/", PKI_MOUNT)

        # Generate a self-signed root CA on first run.
        try:
            client.secrets.pki.read_ca_certificate(parse_ca=True, mount_point=PKI_MOUNT)
        except Exception:  # noqa: BLE001
            client.secrets.pki.generate_root(
                internal_backend=True,
                common_name="Tryn-Observed Agent CA",
                issuer_name="tryn-root-2026",
                ttl="87600h",
                mount_point=PKI_MOUNT,
            )
            log.info("generated Tryn root CA at pki/")

        # Configure a role for agent client certs. Vault uses URI SANs to
        # bind certs to a specific agent UUID so a stolen cert can't be
        # replayed as a different agent.
        try:
            client.secrets.pki.read_role(name=PKI_ROLE, mount_point=PKI_MOUNT)
        except Exception:  # noqa: BLE001
            client.secrets.pki.create_or_update_role(
                name=PKI_ROLE,
                client_flag=True,
                ttl=PKI_TTL,
                max_ttl="180d",
                no_store=True,
                uri_sans=["spiffe://tryn.observed/agent/{{identity.entity.id}}"],
                mount_point=PKI_MOUNT,
            )
            log.info("created Vault PKI role %s", PKI_ROLE)
        return True
    except Exception as exc:  # noqa: BLE001
        log.error("ensure_pki_engine failed: %r", exc)
        return False


def issue_agent_certificate(
    agent_id: str, common_name: Optional[str] = None
) -> dict[str, str]:
    """Issue a 90-day mTLS client certificate for an agent.

    Returns a dict with keys: certificate, private_key, issuing_ca, serial_number.
    Raises on Vault errors. The caller (POST /gate/agents/register) is
    expected to write the certificate + private key back to the registering
    team and store the serial number in agents.mtls_cert_id.
    """
    client = get_client()
    cn = common_name or f"agent-{agent_id}"
    resp = client.secrets.pki.generate_credential(
        name=PKI_ROLE,
        common_name=cn,
        uri_sans=[f"spiffe://tryn.observed/agent/{agent_id}"],
        mount_point=PKI_MOUNT,
    )
    cert = resp["data"]["certificate"]
    key = resp["data"]["private_key"]
    ca_pem = client.secrets.pki.read_ca_certificate(
        mount_point=PKI_MOUNT, format="pem"
    )
    # hvac returns either str or dict depending on format; normalize.
    if isinstance(ca_pem, dict):
        ca_pem = ca_pem.get("data", ca_pem.get("certificate", ""))
    serial = client.secrets.pki.read_certificate(
        certificate=cert, mount_point=PKI_MOUNT
    )
    serial_number = ""
    try:
        serial_number = serial.get("data", {}).get("serial_number", "") if isinstance(serial, dict) else ""
    except Exception:  # noqa: BLE001
        pass
    return {
        "certificate": cert,
        "private_key": key,
        "issuing_ca": ca_pem if isinstance(ca_pem, str) else str(ca_pem),
        "serial_number": serial_number,
        "common_name": cn,
        "ttl": PKI_TTL,
    }


def revoke_agent_certificate(serial_number: str) -> bool:
    """Revoke a previously issued agent cert (e.g. on suspension)."""
    try:
        client = get_client()
        client.secrets.pki.revoke_certificate(
            serial_number=serial_number, mount_point=PKI_MOUNT
        )
        log.info("revoked agent cert serial=%s", serial_number)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("revoke_agent_certificate(%s) failed: %r", serial_number, exc)
        return False


def read_ca_bundle() -> str:
    """Return the PEM-encoded issuing CA used to verify client certs.

    The ASGI middleware (see main.py) loads this once at startup and pins
    it as the trust anchor for incoming mTLS connections.
    """
    client = get_client()
    ca = client.secrets.pki.read_ca_certificate(mount_point=PKI_MOUNT, format="pem")
    if isinstance(ca, dict):
        return ca.get("data", ca.get("certificate", ""))
    return ca if isinstance(ca, str) else str(ca)
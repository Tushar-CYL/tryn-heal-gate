#!/usr/bin/env python3
"""
Generate self-signed dev TLS certs for Elasticsearch, Kibana, Grafana.

Phase 8 — only for dev. Production uses certs from the internal CA
(see docs/secrets-rotation.md#tls-cert-rotation). The certs generated
here are intentionally self-signed — they're meant to let the stack
boot, not to provide any real security.

This script uses the `cryptography` library (already a transitive
dependency of httpx / hvac / qdrant-client) so it works without the
Git-Bash-vs-openssl subject-rewriting problem on Windows.

Outputs (relative to repo root):
  infra/configs/elasticsearch/certs/
    ca.crt, ca.key
    es.crt, es.key, http.p12, transport.p12
    kibana.crt, kibana.key
    grafana.crt, grafana.key

Run:
  python scripts/generate-dev-tls-certs.py
or
  bash scripts/generate-dev-tls-certs.sh  # wraps the python script
"""

import datetime
import ipaddress
import os
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


REPO_ROOT = Path(__file__).resolve().parent.parent
CERT_DIR = REPO_ROOT / "infra" / "configs" / "elasticsearch" / "certs"
CERT_DIR.mkdir(parents=True, exist_ok=True)


def _gen_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _write_key(path: Path, key: rsa.RSAPrivateKey) -> None:
    path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )


def _write_cert(path: Path, cert: x509.Certificate) -> None:
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def _make_ca() -> tuple[x509.Certificate, rsa.RSAPrivateKey]:
    """Self-signed CA that signs the three service certs."""
    key = _gen_key()
    subject = issuer = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "tryn-dev-ca")]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.utcnow())
        .not_valid_after(datetime.datetime.utcnow() + datetime.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert, key


def _make_service_cert(
    name: str,
    service_cn: str,
    sans: list[x509.GeneralName],
    ca_cert: x509.Certificate,
    ca_key: rsa.RSAPrivateKey,
) -> tuple[x509.Certificate, rsa.RSAPrivateKey]:
    """CA-signed cert for one service (ES / Kibana / Grafana)."""
    key = _gen_key()
    subject = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, service_cn)]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.utcnow())
        .not_valid_after(datetime.datetime.utcnow() + datetime.timedelta(days=365))
        .add_extension(
            x509.SubjectAlternativeName(sans),
            critical=False,
        )
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None),
            critical=True,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage(
                [x509.oid.ExtendedKeyUsageOID.SERVER_AUTH],
            ),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    return cert, key


def _to_pkcs12_keystore(
    cert_path: Path,
    key_path: Path,
    ca_path: Path,
    out_path: Path,
) -> None:
    """Build http.p12 — ES keystore containing the node's leaf cert + key
    + CA chain. We shell out to openssl because Python's `cryptography`
    pkcs12 serializer produces a bundle where the leaf cert lacks the
    localKeyID that links it to the key, which ES then rejects with
    "PKCS12 keystore does not contain a private key entry". openssl
    links the key and cert via shared localKeyID by default.

    On Git Bash on Windows, openssl's -subj/-name flags get rewritten
    by MSYS path translation. We avoid that by using the command-line
    flag form `-name "http"` with MSYS_NO_PATHCONV=1 already exported.
    """
    import subprocess

    subprocess.run(
        [
            "openssl",
            "pkcs12",
            "-export",
            "-in", str(cert_path),
            "-inkey", str(key_path),
            "-certfile", str(ca_path),
            "-name", "http",
            "-caname", "ca",
            "-out", str(out_path),
            "-password", "pass:",
        ],
        check=True,
    )


def _to_pkcs12_truststore(
    ca_path: Path,
    out_path: Path,
) -> None:
    """Build transport.p12 — ES truststore (CA-only). Kept for symmetry
    with how ES's own certutil output is shaped; in practice we point
    xpack.security.transport.ssl.certificate_authorities at ca.crt
    directly because ES 8.x rejects PKCS12 truststores that lack the
    2.16.840.1.113894.746875.1.1 anchor OID marker (only `elasticsearch-
    certutil` and JDK `keytool` produce those).

    Even so we ship transport.p12 so future builds that want PKCS12
    truststores can `keytool -importkeystore` it into a JDK-format
    keystore with the right OID.
    """
    import subprocess

    subprocess.run(
        [
            "openssl",
            "pkcs12",
            "-export",
            "-nokeys",
            "-in", str(ca_path),
            "-caname", "ca",
            "-out", str(out_path),
            "-password", "pass:",
        ],
        check=True,
    )


def _sans_for(service: str) -> list[x509.GeneralName]:
    """SAN list shared by every service — both the docker-network name
    and 'localhost' so dev containers can resolve themselves either way."""
    return [
        x509.DNSName(service),
        x509.DNSName("localhost"),
        x509.DNSName(f"tryn-{service}"),
        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
    ]


def main() -> int:
    print(f"==> CA + service certs in {CERT_DIR}")

    # CA
    ca_cert, ca_key = _make_ca()
    _write_cert(CERT_DIR / "ca.crt", ca_cert)
    _write_key(CERT_DIR / "ca.key", ca_key)
    print("    ca.crt, ca.key")

    # Per-service certs
    for svc in ("es", "kibana", "grafana"):
        cert, key = _make_service_cert(
            name=svc,
            service_cn=svc,
            sans=_sans_for(svc),
            ca_cert=ca_cert,
            ca_key=ca_key,
        )
        _write_cert(CERT_DIR / f"{svc}.crt", cert)
        _write_key(CERT_DIR / f"{svc}.key", key)
        print(f"    {svc}.crt, {svc}.key")

    # ES PKCS12 keystores (required by xpack.security.transport.ssl)
    # We use a separate "elasticsearch" CN cert for the node identity
    # rather than the "es" CN cert above, because the typed OpenSSL
    # cert path wants the node cert separately. The cert is written
    # out under es.crt / es.key for convenience and then re-written
    # under elasticsearch.crt for the PKCS12 step.
    es_node_cert, es_node_key = _make_service_cert(
        name="es",
        service_cn="elasticsearch",
        sans=_sans_for("elasticsearch"),
        ca_cert=ca_cert,
        ca_key=ca_key,
    )
    es_node_cert_path = CERT_DIR / "elasticsearch.crt"
    es_node_key_path = CERT_DIR / "elasticsearch.key"
    _write_cert(es_node_cert_path, es_node_cert)
    _write_key(es_node_key_path, es_node_key)
    # http.p12 = leaf cert + private key + CA (keystore for outbound TLS)
    _to_pkcs12_keystore(
        es_node_cert_path, es_node_key_path, CERT_DIR / "ca.crt",
        CERT_DIR / "http.p12",
    )
    # transport.p12 = CA-only truststore. ES 8.x rejects PKCS12
    # truststores without the 2.16.840.1.113894.746875.1.1 anchor OID
    # marker, so we point xpack.security.transport.ssl.certificate_
    # authorities at ca.crt (PEM) instead. This file is shipped for
    # symmetry and future `keytool -importkeystore` flows.
    _to_pkcs12_truststore(CERT_DIR / "ca.crt", CERT_DIR / "transport.p12")
    print("    http.p12, transport.p12 (ES PKCS12 keystore + truststore)")

    print()
    print("==> certs generated")
    print()
    print("WARNING: these are self-signed dev certs. Do not use in production.")
    print("         See docs/secrets-rotation.md#tls-cert-rotation for the")
    print("         production swap-in procedure.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

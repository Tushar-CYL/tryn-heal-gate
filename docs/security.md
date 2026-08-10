# Tryn-Observed — Security Hardening Checklist

This document is the index for every security control shipped in Tryn-Observed
phases 1–8. Each control lists: **what it does**, **how to verify it's on**,
**how to disable it (for dev only)**, and **where it lives in the code**.

Production deployment must satisfy every item in the "Production must" column.
Dev / single-machine deployments are permitted to relax items marked
"Dev only" — never relax anything else.

| #  | Control                              | Production must | Dev may relax | Where it lives |
|----|--------------------------------------|-----------------|---------------|----------------|
| 1  | Authentication at every layer        | ✅              |               | `docs/security.md#authentication` |
| 2  | Authorization via OPA                | ✅              |               | `infra/configs/opa/policies/gate.rego` |
| 3  | Authorization via Keycloak roles     | ✅              |               | `infra/configs/keycloak/realm-export.json` |
| 4  | DB permission grants (least-priv)    | ✅              |               | `infra/migrations/001_initial_schema.sql` |
| 5  | Immutable append-only audit log      | ✅              |               | `infra/migrations/001_initial_schema.sql` |
| 6  | OTel trace per decision + cycle      | ✅              |               | `agents/*/observability/` |
| 7  | pgcrypto column encryption           | ✅              | ✅            | `infra/migrations/001_initial_schema.sql` |
| 8  | Vault-encrypted secrets at rest      | ✅              |               | `agents/*/services/vault.py` |
| 9  | TLS — Elasticsearch                  | ✅              | ✅ (cert OK)  | `infra/configs/elasticsearch/elasticsearch.yml` |
| 10 | TLS — Kibana                         | ✅              | ✅ (cert OK)  | `infra/configs/kibana/kibana.yml` |
| 11 | TLS — Grafana                        | ✅              | ✅ (cert OK)  | `infra/configs/grafana/grafana.ini` |
| 12 | Network isolation (no host ports)    | ✅              |               | `infra/docker-compose.yml` |
| 13 | Per-agent rate limiting              | ✅              |               | `agents/*/middleware/rate_limit.py` |
| 14 | TOTP on admin role (Keycloak)        | ✅              |               | `infra/configs/keycloak/realm-export.json` |
| 15 | Vulnerability scanning in CI         | ✅              |               | `.github/workflows/security-scan.yml` |
| 16 | Container image scanning in CI       | ✅              |               | `.github/workflows/security-scan.yml` |
| 17 | Secrets rotation procedure           | ✅              |               | `docs/secrets-rotation.md` |
| 18 | Incident response playbook           | ✅              |               | `docs/incident-response.md` |

---

## 1. Authentication

Every external caller authenticates. There is no anonymous path to the gate,
heal, or the audit log.

| Layer | Mechanism | Where |
|-------|-----------|-------|
| External callers | Keycloak Bearer token (`Authorization: Bearer …`) | `infra/configs/keycloak/realm-export.json` |
| Agents → Gate | Phase 9 will add mTLS client certs. Today: API key issued at registration. | `agents/gate/services/vault.py` (Phase 9 deferred) |
| Internal services → Vault | AppRole tokens (TTL ≤ 1h) | `agents/*/services/vault.py` |

**How to verify:**

```bash
# Curl Gate /health with no auth — should still work (it's a probe).
curl http://tryn-gate:8000/gate/health

# Curl Gate /gate/agents with no auth — should return 401 in prod.
curl -i http://tryn-gate:8000/gate/agents
```

---

## 2. Authorization via OPA

`gate.rego` defaults to `deny`. Allow only happens when the agent has the
`tryn-admin` realm role **or** the requested resource is in the agent's
`allowed_resources` list. Anything else — unknown resource, suspended agent,
elevated risk — denies (or escalates, for high-sensitivity writes).

OPA is fail-closed: if the OPA server is unreachable, Gate returns `deny`
rather than `allow`. See `agents/gate/services/opa.py:evaluate`.

**How to verify:**

```bash
curl -X POST http://opa:8181/v1/data/tryn/gate/decision \
  -d '{"input": {"agent": {"roles": [], "allowed_resources": []}, "resource": "x", "action": "read", "resource_sensitivity": "low"}}'
# Expected: { "result": "deny" }
```

---

## 3. Authorization via Keycloak roles

Keycloak realm `tryn` defines four roles (see `realm-export.json`):
`tryn-admin`, `tryn-security`, `tryn-ops`, `tryn-viewer`. UI actions in
`ui/guard-weave-core/` are gated on these role claims (Phase 9).

---

## 4. Database permission grants

In production, `tryn` is a dedicated Postgres role with `SELECT`, `INSERT`,
and `EXECUTE` privileges only. `UPDATE` and `DELETE` are explicitly revoked
on the audit table. See `infra/migrations/001_initial_schema.sql`:

```sql
DO $$
BEGIN
    EXECUTE 'REVOKE UPDATE, DELETE ON TABLE gate_audit_log FROM tryn';
EXCEPTION WHEN undefined_object THEN
    NULL;
END $$;
```

**Dev only:** When `tryn` is the DB owner (default in dev compose), the
`REVOKE` is a no-op. The `tests/unit/security/test_audit_log_immutability.py`
test exercises the production role layer explicitly.

---

## 5. Immutable audit log

`gate_audit_log` is append-only. Inserts happen via `gate_audit_log_writer`
(only successful inserts are kept; never UPDATE/DELETE).

**How to verify:**

```bash
docker exec -it tryn-postgres psql -U tryn -d tryndb -c \
  "UPDATE gate_audit_log SET resource='tampered' WHERE id = '<some-uuid>';"
# Expected: ERROR: permission denied for table gate_audit_log
```

---

## 6. OTel trace per decision + healing cycle

Every Gate decision and every Heal cycle is wrapped in an OTel span. The
`otel_trace_id` is recorded on the audit log row so an audit entry can be
cross-referenced with the corresponding trace.

---

## 7. pgcrypto column encryption (sensitive fields)

`pgcrypto` extension is enabled in `001_initial_schema.sql`. Production
deployments should encrypt columns holding PII / financial / secrets at the
column level. (Field-by-field policy is not yet wired; this is documented
intent. See TODO in `001_initial_schema.sql`.)

---

## 8. Vault-encrypted secrets at rest

All long-lived secrets (DB password, LiteLLM key, OpenAI key, JWT signing
keys) are written into Vault under `secret/tryn/...` rather than the
compose `.env`. The `tryn` service uses AppRole auth, so even Vault read
access is short-lived.

---

## 9–11. TLS — Elasticsearch / Kibana / Grafana

All three services are served over HTTPS in production. The dev certs under
`infra/configs/elasticsearch/certs/` are self-signed; production swaps in
certs from the internal CA. See `docs/secrets-rotation.md#tls-cert-rotation`.

**How to verify:**

```bash
# ES
curl -k https://localhost:9200/_cluster/health
# Kibana
curl -k https://localhost:5601/api/status
# Grafana
curl -k https://localhost:3000/api/health
```

**Dev only:** Production must NOT pass `-k` (skip-cert-verify). The dev
certs are intentionally self-signed.

---

## 12. Network isolation

Internal services (`postgres`, `redis`, `qdrant`, `redpanda`, `vault`, `opa`,
`keycloak`) have **no host ports**. They are reachable only from inside the
`tryn-internal` Docker bridge. Operators reach them via `docker exec` for
debugging. The CI workflow asserts this — see
`.github/workflows/security-scan.yml`.

---

## 13. Per-agent rate limiting

Every Gate and Heal request increments a Redis-backed per-agent counter
keyed `tryn:ratelimit:{agent_id}` with a 60s TTL. When the counter exceeds
`RATE_LIMIT_PER_MINUTE` (default 600), the response is HTTP 429 with a
`Retry-After` header. Health and metrics endpoints are exempt.

The middleware fails open: a Redis outage logs a warning and lets requests
through. Set `RATE_LIMIT_FAIL_CLOSED=1` to switch to fail-closed.

---

## 14. TOTP on admin role

Keycloak's `otpPolicyType` is set to `totp` (30s period, 6 digits, HMAC-SHA1).
The seed `admin@tryn.local` user has `CONFIGURE_TOTP` in `requiredActions`,
so Keycloak forces a TOTP enrolment before the first successful login.

**How to verify:**

1. Open `http://localhost:3100/auth/realms/tryn/account/` (or whatever the
   Keycloak proxy URL is in your environment).
2. Log in as `admin@tryn.local` / `admin`.
3. Keycloak redirects to the TOTP enrolment page (scan the QR code with
   Google Authenticator / 1Password / Authy).

---

## 15–16. Vulnerability + container scanning in CI

The `security-scan` workflow runs on every push, every PR, and weekly. It
fails the build on:

- `pip-audit` CRITICAL or HIGH findings against any `requirements.txt`
- `trivy` CRITICAL or HIGH findings on any built image (with `ignore-unfixed`)
- `trivy config` CRITICAL or HIGH findings on `infra/docker-compose.yml`
- A network-policy assertion that internal services have no host ports
- An assertion that TLS is enabled on Elasticsearch
- An assertion that TOTP is required on the admin user
- An assertion that rate-limit middleware files exist

The workflow file is `.github/workflows/security-scan.yml`. Schedule is
Mondays 06:00 UTC; schedule cron can be tightened later if the team finds
weekly is too slow.

---

## 17. Secrets rotation

See `docs/secrets-rotation.md`.

---

## 18. Incident response

See `docs/incident-response.md`.

---

## Audit log: tamper-detection

A nightly job (see `scripts/compute-audit-hmac.sh`, scheduled by the
`tryn-scheduler` container at 01:00 UTC) computes an HMAC-SHA256 over
every row written to `gate_audit_log` on the previous calendar day and
stores the digest in `gate_audit_log_hmac`. The HMAC key is read from
Vault at `secret/tryn/audit/hmac_key` (auto-generated on first run).

The verify script `scripts/verify-audit-log.sh` walks every digest in
`gate_audit_log_hmac`, recomputes the HMAC for that day, and compares
it to the stored value. It also flags **gap dates** — calendar days
that have audit rows but no digest (using the SQL view
`v_audit_hmac_gaps`) — which indicate the nightly job failed silently.

Exit codes:
- `0` — every digest matches, no gaps
- `1` — at least one mismatch (tampering) or gap (job failure)
- `2` — Vault or Postgres unreachable

Run on demand:
```bash
bash scripts/verify-audit-log.sh                 # all dates
bash scripts/verify-audit-log.sh --since 2026-08-01
```

Daily CI gate:
```yaml
- name: Verify audit log integrity
  run: bash scripts/verify-audit-log.sh
```

---

## Out of scope (deferred)

- **mTLS between agents and Gate** — Wired in Phase 8 via Vault PKI
  (see `agents/gate/services/vault.py` PKI methods and
  `agents/gate/middleware/mtls.py`). Set `TRYN_REQUIRE_MTLS=true` and
  switch to `infra/configs/nginx/nginx.mtls.conf` to enforce.
- **TLS between Gate and internal services** — Phase 8 (ES, Kibana,
  Grafana, Keycloak all TLS).
- **LUKS at-rest encryption** — host-level concern; documented intent only.

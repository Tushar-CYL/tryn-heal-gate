# Tryn-Observed — Secrets Rotation Procedures

This document covers every secret in the Tryn-Observed stack: where it lives,
how to rotate it, the expected service impact during rotation, and how to
verify the rotation succeeded.

> **Before rotating anything:** schedule a maintenance window, snapshot the
> data volumes (`docker run --rm -v tryn-<name>_data:/data -v $(pwd):/backup
> alpine tar czf …`), and confirm the on-call rota knows.

---

## Vault AppRole credentials

**Where:** Vault path `auth/approle/login/tryn-gate` and `…/tryn-heal`.

**TTL:** 1h. **Auto-rotation shipped in Phase 8** via
`scripts/rotate-vault-secrets.sh`, run weekly by the `tryn-scheduler`
container (cron entry in `infra/configs/scheduler/crontab.txt`). The
script rotates every AppRole listed in `$TRYN_APPROLES` (default
`tryn-gate tryn-heal tryn-observer tryn-litellm`), restarts the
consumer container, waits for it to come back healthy, and only then
destroys the old secret-id. A failed rotation keeps the old secret-id
intact so the operator can re-run the script.

**Manual rotation:**

If you need to rotate immediately (suspected leak, audit, etc.) without
waiting for the cron schedule:

**Rotation procedure:**

1. Run the rotation script:
   ```bash
   VAULT_TOKEN=$(cat ~/.tryn/vault-token) bash scripts/rotate-vault-secrets.sh
   ```
2. The script will: generate a new secret-id for each AppRole, stage it
   in Vault KV at `secret/tryn/<role>/rotation`, restart the consumer
   container, wait for health, then destroy the old secret-id.
3. If the script fails on a role, the old secret-id is NOT destroyed —
   fix the issue and re-run.

**Manual rotation (skip the script):**

If you need to rotate immediately (suspected leak, audit, etc.) without
waiting for the cron schedule:
   ```bash
   docker exec -it tryn-vault \
     vault write -f auth/approle/role/tryn-gate/secret-id
   ```
2. Note the new `secret_id`. It is shown only once.
3. Update the secret in Vault under `secret/tryn/gate` and `secret/tryn/heal`.
4. Restart the service so it picks up the new credential:
   ```bash
   docker restart tryn-gate
   docker restart tryn-heal
   ```
5. Verify health:
   ```bash
   curl http://localhost:8000/gate/health  # checks["vault"] == "ok"
   ```

**Expected downtime:** ~5s per service restart.

**Old secret invalidation:** the rotation script destroys the old
secret-id automatically once the new one is verified.

---

## LiteLLM master key

**Where:** Vault path `secret/tryn/litellm`. The compose env
`LITELLM_MASTER_KEY` is a dev fallback only.

**Rotation procedure:**

1. Issue a new key:
   ```bash
   docker exec -it tryn-litellm \
     litellm --new-master-key  # or use the LiteLLM admin API
   ```
2. Update Vault:
   ```bash
   docker exec -it tryn-vault \
     vault kv put secret/tryn/litellm master_key="<new-key>"
   ```
3. Restart `tryn-litellm`:
   ```bash
   docker restart tryn-litellm
   ```
4. Restart `tryn-gate` and `tryn-heal` so they pick up the new key.
5. Verify health (`checks["litellm"] == "ok"`).

**Expected downtime:** ~10s total (3 container restarts).

---

## Postgres password

**Where:** Vault path `secret/tryn/postgres`. Dev fallback
`POSTGRES_PASSWORD` in `.env`.

**Rotation procedure:**

This is a coordinated rotation: Postgres needs the new password AND the
service needs the new password AND the service can't be reading the
password while you're rotating it.

1. Set the new password as a Postgres superuser:
   ```bash
   docker exec -it tryn-postgres psql -U postgres -c \
     "ALTER USER tryn PASSWORD '<new-password>';"
   ```
2. Update Vault:
   ```bash
   docker exec -it tryn-vault \
     vault kv put secret/tryn/postgres password="<new-password>"
   ```
3. Restart `tryn-gate` and `tryn-heal` so they pick up the new Vault value.
4. Verify health (`checks["postgres"] == "ok"`).

**Important:** Vault's AppRole for the service can't authenticate while
the service is restarting. The service has a Vault token cached in memory;
once that token expires (1h TTL), a Vault restart requires a new AppRole
login. Plan accordingly.

**Expected downtime:** ~10s.

---

## Keycloak admin password

**Where:** Vault path `secret/tryn/keycloak`. Dev fallback
`KEYCLOAK_ADMIN_PASSWORD` in `.env`.

**Rotation procedure:**

1. Open Keycloak's admin console (in dev: `http://localhost:8080`).
   For prod, this should be proxied through `nginx` at `/auth`.
2. Log in as `admin` with the current password.
3. **Users → admin → Credentials → Set Password** (you'll need to
   temporarily disable "Temporary" so the admin doesn't have to change it
   on next login).
4. Update Vault:
   ```bash
   docker exec -it tryn-vault \
     vault kv put secret/tryn/keycloak admin_password="<new-password>"
   ```
5. The new password takes effect immediately. Restarting Keycloak is
   **not** required.

**Expected downtime:** none.

**Important:** if the on-call forgot the old password, follow the
"forgot password" flow from the realm export — there's a temporary
fallback to `admin` (dev only).

---

## Elasticsearch password

**Where:** Vault path `secret/tryn/elasticsearch`. Dev fallback
`ELASTIC_PASSWORD` in `.env`.

**Rotation procedure:**

1. Set the new password:
   ```bash
   docker exec -it tryn-elasticsearch \
     curl -kfs -u "elastic:$ELASTIC_PASSWORD" \
     -X POST "https://localhost:9200/_security/user/elastic/_password" \
     -H "Content-Type: application/json" \
     -d '{"password":"<new-password>"}'
   ```
2. Update Vault:
   ```bash
   docker exec -it tryn-vault \
     vault kv put secret/tryn/elasticsearch password="<new-password>"
   ```
3. Restart Kibana (so it picks up the new password from Vault):
   ```bash
   docker restart tryn-kibana
   ```
4. Restart `tryn-gate` and `tryn-heal` — they use the elasticsearch
   write user, not the `elastic` superuser.

**Expected downtime:** ~15s.

---

## TLS cert rotation

**Where:** `infra/configs/elasticsearch/certs/` (dev) or Vault
`secret/tryn/tls/` (prod).

**Rotation procedure:**

1. **Generate the new cert.** In production, the internal CA signs the
   new cert. In dev, you can use `scripts/generate-dev-certs.sh` (not
   yet written; use `openssl req -x509 …` for now):
   ```bash
   openssl req -x509 -newkey rsa:4096 -nodes \
     -keyout grafana.key -out grafana.crt \
     -days 365 -subj "/CN=grafana"
   ```
2. **Verify the new cert matches the SAN** in the running container's
   `server.crt` (`openssl x509 -in grafana.crt -text | grep DNS`).
3. **Mount the new cert.** Replace the files in
   `infra/configs/elasticsearch/certs/`. The Grafana / Kibana /
   Elasticsearch containers pick them up on next start.
4. **Restart the services:**
   ```bash
   docker restart tryn-elasticsearch tryn-kibana tryn-grafana
   ```
5. **Verify:**
   ```bash
   curl -kv https://localhost:3000/api/health 2>&1 | grep "subject:"
   ```

**Expected downtime:** ~10s per service.

**Cadence:** the dev certs are valid for 1 year. Production certs are
typically rotated every 90 days. Set a calendar reminder.

**Important:** rotation is required BEFORE the cert expires. An expired
cert causes every request to fail with `x509: certificate has expired`.

---

## Keycloak TOTP reset (forgotten device)

**Where:** the admin's authenticator app.

**Reset procedure:**

1. Open Keycloak admin console.
2. **Users → admin → Credentials → Delete OTP credential.**
3. The user is forced to re-enroll on next login.

---

## Postgres service-account password

**Where:** the `tryn` user in Postgres.

This is the password used by Gate / Heal / offline-mode scripts. It is
**separate** from the Postgres superuser password.

**Rotation procedure:**

1. Connect as the superuser and rotate:
   ```bash
   docker exec -it tryn-postgres psql -U postgres -c \
     "ALTER USER tryn PASSWORD '<new-password>';"
   ```
2. Update Vault:
   ```bash
   docker exec -it tryn-vault \
     vault kv put secret/tryn/postgres password="<new-password>"
   ```
3. Restart `tryn-gate` and `tryn-heal`.

---

## Vault root token

**Where:** Vault itself.

The dev root token (`tryn-dev-root-token`) is committed to `.env` for
convenience. **In production, the root token is held by the security team
and rotated as part of the Vault unseal ceremony.**

**Rotation procedure (production):**

1. Generate a new root token:
   ```bash
   docker exec -it tryn-vault vault operator generate-root
   ```
2. The new root token is generated with a one-time password (OTP) that
   must be entered by **at least 3 of 5 key holders** to unseal.
3. Distribute the OTP shares via an out-of-band channel (Signal, in-person).
4. Store the new root token in the team's shared password manager
   (1Password vault).

---

## Out of scope (deferred)

- **mTLS key rotation** — Phase 8 (Vault PKI, automatic; client cert
  TTL is 90 days, configurable via VAULT_PKI_TTL).
- **LiteLLM provider key rotation** (the upstream Groq / OpenAI / Ollama
  API keys) — these are environment-specific and managed by each provider.
  Re-run the LiteLLM master key rotation procedure after updating them.

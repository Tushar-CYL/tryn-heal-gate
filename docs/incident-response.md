# Tryn-Observed — Incident Response Playbook

> **Rule zero:** When in doubt, **fail closed**. OPA does this by default
> (any unreachable / unknown condition → `deny`). Gate and Heal follow.

This document covers the four scenarios that can't be solved by simply
restarting a service. For each, it lists: **signal**, **first action**,
**investigation**, **recovery**, and **post-mortem** steps.

---

## 1. Collusion event detected

**Signal:**
- `collusion_flag = true` on a Gate decision row (`gate_audit_log`).
- Gate returns HTTP 200 with `decision: "block"` on the agent request.
- (Phase 5) Kibana / Grafana alert fires on `tryn_gate_collusion_total`.

**First action (within 5 minutes):**
1. Page the security on-call (`@tryn-security` in PagerDuty).
2. Suspend the implicated agents:
   ```bash
   docker exec -it tryn-postgres psql -U tryn -d tryndb -c \
     "UPDATE agents SET status='suspended', trust_score=0.0 WHERE id = ANY(ARRAY['<aid1>','<aid2>']);"
   ```
3. Capture the evidence — `gate_audit_log` rows, OTel trace IDs, Kafka
   messages on `tryn.gate.flags`. **Do not delete.**

**Investigation:**
1. Pull the OTel trace for the suspicious request from Jaeger /
   Tempo (`otel_trace_id` from the audit row).
2. Check `agents_collusion_evidence` in Redis
   (`tryn:collusion:{agent_id}` sorted sets, last 10 minutes).
3. Determine whether the collusion was:
   - **Coordinated breach** (both agents compromised) — escalate to §2.
   - **Misconfigured agents** (the same team runs two agents that
     legitimately hit different sensitive resource types in a short
     window). Fix the agent registry and lift the suspension.
   - **False positive** (OPA mis-classified sensitivity). Tune
     `resource_sensitivity` in `gate.rego`.

**Recovery:**
- Coordinated breach: do not unsuspend agents until §2 is closed out.
- Misconfiguration: edit `agents.allowed_resources` so the two agents no
  longer touch the sensitive combination. Then unsuspend.
- False positive: edit `infra/configs/opa/policies/gate.rego`, redeploy.

**Post-mortem:**
1. Write the timeline into `docs/postmortem/YYYY-MM-DD-<id>.md`.
2. Add a regression test to `tests/unit/security/test_opa_*.py` that
   asserts the new edge case.
3. If the OPA rule changed, also bump the policy version in
   `policies` table.

---

## 2. Gate or Heal compromised

**Signal:**
- A Gate or Heal container is showing unexpected network egress
  (Prometheus `tryn_gate_egress_bytes_total` spikes, or `docker logs`
  shows connections to IPs outside the compose network).
- Anomalous config changes (`infra/configs/opa/policies/gate.rego` edited,
  agents.mtls_cert_id changed).
- Vault audit log shows unexpected token issuance.

**First action (within 5 minutes):**
1. **Network-isolate the compromised service.** Stop the container and
   bring it back up on a fresh image with `--network=none`, so the
   forensic investigator can dump memory without the box reaching out.
   ```bash
   docker stop tryn-gate
   docker run --rm -it --network=none \
     --name tryn-gate-triage \
     -v tryn-gate-triage:/data \
     tryn-gate:latest /bin/sh
   ```
2. Page the security on-call + the infra on-call.
3. Rotate **all** secrets. See `docs/secrets-rotation.md` — every secret
   the compromised service could read is now suspect.

**Investigation:**
1. Dump the container's filesystem (`docker cp tryn-gate-triage:/ /tmp/tryn-gate-fs`).
2. Pull Vault audit log for the past 30 days. Look for AppRole logins from
   IPs not matching the operator subnet.
3. Pull the `gate_audit_log` rows from the past 30 days. Look for any
   decision that the on-call team didn't expect.
4. Pull Kafka messages from `tryn.gate.decisions`, `tryn.gate.flags`,
   `tryn.heal.resolutions` for the same window.
5. If the breach crossed into PostgreSQL: check `gate_audit_log` for
   signs of UPDATE/DELETE attempts (in production, those should be
   rejected by the role layer; see §5 of `docs/security.md`).

**Recovery:**
1. Rebuild the service image from a known-clean commit (`git checkout`).
2. Rotate Vault AppRole credentials for the service. See
   `docs/secrets-rotation.md#vault-approle`.
3. Rotate the LiteLLM master key (the compromised service may have read it).
4. Redeploy. The compose `tryn-gate` and `tryn-heal` services have no
   host port mapping (Phase 8), so an attacker can't reach them
   directly even with the new image.
5. Run `bash scripts/verify-phase8.sh` to confirm security controls
   are still in place post-recovery.

**Post-mortem:**
1. Write up the timeline and root cause.
2. If the breach vector was a CVE in a dependency, file a ticket to
   upgrade.
3. If the breach vector was a misconfiguration, add a regression to
   `.github/workflows/security-scan.yml`.

---

## 3. Vault seal lost

**Signal:**
- `docker exec tryn-vault vault status` returns
  `Sealed: true` (i.e. Vault restarted and the dev unseal flow didn't fire).
- Gate/Heal start failing health checks with `vault: 503`.
- `docker logs tryn-vault` shows panic messages.

**First action (within 10 minutes):**
1. Determine **why** Vault sealed. Common reasons:
   - Vault container restarted and dev-mode unseal didn't run.
   - An operator manually sealed Vault (`vault operator seal`).
   - A `SIGHUP` triggered seal (rare, only on persistent-storage failure).
2. In dev (auto-unseal off), unseal with the dev root token:
   ```bash
   docker exec -it tryn-vault vault operator unseal \
     "$(cat .vault-keys/root-token)"
   ```
3. In production, unseal with the unseal keys held by the security team.
   Each key is held by a different person. **No single person can
   unseal alone.**

**Investigation:**
1. Check Vault audit log (`vault audit list`):
   ```bash
   docker exec -it tryn-vault vault audit list
   ```
2. Look for unexpected seal/unseal cycles. A repeat seal without a
   matching restart is suspicious.
3. Check the persistent volume (`vault_data`). If the volume is
   empty/corrupted, the seal is irreversible — proceed to **Recovery**.

**Recovery:**
1. If the seal was triggered by a benign restart, unseal (above) and
   confirm health:
   ```bash
   curl http://vault:8200/v1/sys/health | jq '.sealed,.initialized'
   ```
2. If the persistent volume is lost, you need to re-initialize Vault
   from scratch and re-issue all the AppRoles. This is destructive —
   **page the security on-call first.**
3. After recovery, rotate every secret that was stored in Vault. Any
   secret that may have leaked while Vault was sealed is suspect.
   See `docs/secrets-rotation.md`.

**Post-mortem:**
1. If a benign restart caused the seal, document the unseal runbook
   for future on-call engineers. The CI workflow should fail if Vault
   doesn't come back up healthy within 30s of restart — file a ticket.
2. If the seal was caused by an attacker, treat the situation as §2
   (Gate or Heal compromised) — the attacker may have read secrets
   while Vault was sealed.

---

## 4. Audit log tampered with

**Signal:**
- A row in `gate_audit_log` is missing — daily count drops.
- A row's `decision`, `risk_score`, or `opa_result` doesn't match the
  OTel trace.
- The nightly HMAC digest (`scripts/verify-audit-log.sh`) mismatches
  the previous day's digest.

**First action (within 15 minutes):**
1. Page the security on-call.
2. **Take Postgres offline** to stop any further tampering.
   ```bash
   docker stop tryn-gate tryn-heal  # so they stop writing
   # Snapshot the data volume BEFORE any analysis
   docker run --rm -v tryn-postgres_data:/data -v $(pwd):/backup alpine \
     tar czf /backup/postgres-snapshot-$(date +%s).tar.gz /data
   ```
3. Restore the snapshot to a fresh Postgres for analysis:
   ```bash
   docker run -d --name tryn-postgres-forensics \
     -v tryn-postgres-snapshot:/var/lib/postgresql/data \
     postgres:16-alpine
   ```

**Investigation:**
1. Diff the current `gate_audit_log` against the daily HMAC digest
   from Vault (`scripts/verify-audit-log.sh` will identify the rows
   that don't match the digest).
2. Cross-reference with OTel traces — for each tampered row, the
   trace_id is still in `traces-*` Elasticsearch indexes. Look up the
   trace to determine what the **original** decision was.
3. Identify the Postgres role that wrote the tamper. In production,
   `tryn` cannot UPDATE/DELETE — so a tampered row implies:
   - Someone used the DB owner role (root), OR
   - Someone bypassed Postgres entirely (restored an old backup).
4. Identify the time window of tampering and pull every audit row
   + every Kafka message from that window.

**Recovery:**
1. **Do not delete tampered rows.** Mark them with a
   `tampred_with: true` flag (add column if missing — see
   `infra/migrations/002_audit_tamper_marker.sql` if it exists,
   otherwise file a migration).
2. Re-insert any missing rows from the OTel trace data, marked as
   `restored_from_trace: true`.
3. Rotate every Postgres credential. Rotate the Vault AppRole that
   writes to `gate_audit_log`. See `docs/secrets-rotation.md`.
4. Re-enable Gate and Heal.

**Post-mortem:**
1. Write up the timeline.
2. If the tamper was done via the DB owner role, the production
   Postgres config needs to bind to a non-root user. File a ticket.
3. If the tamper was done via backup restore, audit the backup
   storage (who has access, where are backups held).

---

## General — what to do first

If you don't know which scenario you're in:

1. Run `bash scripts/verify-phase8.sh` and confirm all 6 checks pass.
   If they do, security controls are still in place — focus on
   identifying the breach vector rather than rebuilding controls.
2. Pull `docker logs tryn-gate tryn-heal tryn-vault --since 1h`.
3. Page the security on-call.

---

## Complete host or cluster loss — disaster recovery

The host running the Tryn-Observed Docker Compose stack is destroyed,
unrecoverable, or has lost all attached volumes. This is distinct from
the four security scenarios above — there is no compromise to
investigate, but every operator who depended on Tryn is now unable to
authenticate their agents, approve escalations, or read audit history.

### What is at risk

- All data since the last `tryn backup` (default: nightly at 02:00 UTC).
- Active approval sessions in Redis (these are lost; any in-flight
  escalation will need to be re-raised by the requesting agent).
- Current behavioral baselines in Qdrant (lost; rebuild from day-1 of
  agent traffic — agent_risk_score for each registered agent will
  appear low for the first few days while baselines re-establish).
- Live NetworkX dependency graph (lost; Heal rebuilds it on first
  failure event after recovery).

### Recovery procedure

The recovery target is **under 30 minutes from provisioning a new
machine to all services healthy**, assuming the latest backup is
accessible.

1. **Provision a new machine** matching the minimum recommended
   hardware: 4 CPU cores, 8 GB RAM, 40 GB disk, Ubuntu 22.04 LTS (or
   any Linux supported by Docker CE). macOS or Windows 11 with WSL2
   is acceptable for development recovery; production recovery should
   use Linux.
2. **Install prerequisites and clone the repo.**

   ```bash
   curl -fsSL https://get.docker.com | sh
   sudo usermod -aG docker $USER
   newgrp docker
   sudo apt install -y git python3 python3-pip
   git clone https://github.com/tryn-observed/tryn-observed
   cd tryn-observed
   ```
3. **Retrieve the latest backup.** Backups are timestamped tarballs
   produced by `tryn backup` — by default they live at
   `~/tryn-backup-YYYY-MM-DD.tar.gz` on the original host, or at the
   configured S3/GCS/SMB path if `tryn backup` was configured to push
   off-host. Pull the most recent backup file to the new machine, for
   example via `scp`, `aws s3 cp`, or `rclone copy`. **The newer the
   backup, the smaller the data loss window.**
4. **Run `tryn install`.** This installs the `tryn` CLI, writes
   `.env`, and brings the full stack up. The first-time config wizard
   asks for email + LLM provider + Slack webhook — fill in the same
   values that were configured on the lost host (1Password vault or
   your team's runbook should have these).
5. **Run `tryn restore /path/to/backup.tar.gz`.** This stops all
   services, extracts the backup archive in reverse-dependency order
   (postgres → redis → qdrant → elasticsearch → config), restores
   each component, runs `bash scripts/verify-audit-log.sh` as a
   post-restore integrity check (it should exit 0), and starts the
   stack back up. The restore is idempotent — re-running it with the
   same archive is safe.
6. **Verify health.** From the repo root on the new machine:
   ```bash
   bash scripts/verify-all-phases.sh
   curl -fsS http://localhost:3100/api/gate/health
   curl -fsS http://localhost:3100/api/heal/health
   ```
   All 5 phase verifiers (Phase 1, 5, 6, 7, 8, 9, 10) should PASS.
7. **Re-register company agents.** Each agent's mTLS client cert was
   stored on the agent's host (not on the Tryn server). After
   restore, the `agents.mtls_cert_id` column in the restored Postgres
   matches the pre-loss state, but the **Vault PKI CA itself is
   lost** — Vault runs inside the lost container, and the CA private
   key was not part of the backup. Two options:

   - **Recommended:** re-issue every agent's mTLS cert. Call
     `POST /gate/agents/reissue-cert` (or run
     `bash scripts/reissue-all-certs.sh`) to mint a fresh cert for
     every registered agent under the new CA. Distribute the new
     cert+key to each agent team via your secure channel (Slack DM,
     1Password). Old certs are immediately revoked.
   - **Acceptable for short-window recovery:** add `tryn-vault` to
     the backup archive (the CA private key is encrypted by Vault's
     transit layer and safe to back up). On restore, the same CA
     issues the same certs — no re-issuance needed.

8. **Update DNS / proxy / agent config** to point at the new host's
   IP. If you use a stable DNS name (recommended), no action needed.

### Expected recovery time

| Step | Time |
|---|---|
| Provision machine + install Docker | 5 min |
| Clone repo + run tryn install | 5 min |
| Retrieve backup (LAN) | 1 min |
| Retrieve backup (S3 / cross-region) | 2–10 min |
| Run tryn restore | 5 min |
| Verify + re-register agents | 5 min |
| **Total** | **~23 min** (LAN backup) to **~30 min** (cross-region) |

### What to do if the backup is also lost

This is the worst case — no backup, total loss. From a blank machine:

1. Run `tryn install` and bring the stack up (no restore).
2. Re-register every company agent via `POST /gate/agents/register`.
   Purpose vectors, allowed resources, owner emails must all be
   re-entered (or restored from your team's CMDB if maintained).
3. The audit log is empty for the lost period. The platform operates
   normally going forward; the security implication is that any
   agent activity during the lost window is unrecorded. Coordinate
   with the security on-call before declaring recovery complete.
4. Open a post-mortem ticket — cluster loss should not recur if
   backups are configured correctly.

---

## On-call rotation

Security on-call: see `infra/runbooks/oncall-rotation.md` (not yet written;
the team owns this).

---

## Out of scope (deferred)

- **Database forensics tooling** — TBD, Phase 9+.
- **Auto-suspend on collusion** — wired in Phase 8 (R3). Manual override
  remains available via `psql -c "UPDATE agents SET status='suspended' ..."`.

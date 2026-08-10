-- 003_audit_hmac.sql — Phase 8 / R5: tamper-detection for gate_audit_log.
--
-- gate_audit_log is append-only at the role-permission layer (REVOKE
-- UPDATE, DELETE on the tryn user). That stops the running Gate service
-- from mutating rows. But it does not stop someone with database admin
-- access from modifying rows directly. The HMAC table provides
-- independent tamper detection: a daily job computes an HMAC-SHA256
-- over all rows + an HMAC key stored in Vault, and any modification
-- breaks the digest.
--
-- A row is one digest per calendar date. Missing dates = a job failure
-- (alert). Mismatched digest = tampering (page).

CREATE TABLE IF NOT EXISTS gate_audit_log_hmac (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    digest_date  DATE NOT NULL UNIQUE,
    row_count    INTEGER NOT NULL,
    first_id     UUID,
    last_id      UUID,
    hmac_sha256  VARCHAR(64) NOT NULL,
    computed_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_hmac_date ON gate_audit_log_hmac(digest_date DESC);

-- Operational view: gap detection. The nightly job should produce one
-- row per date not in the NOT-to-be-skipped list. Used by
-- scripts/verify-audit-log.sh to flag missing digests.
CREATE OR REPLACE VIEW v_audit_hmac_gaps AS
WITH expected AS (
    SELECT generate_series(
        (SELECT MIN(created_at)::date FROM gate_audit_log),
        CURRENT_DATE - INTERVAL '1 day',
        '1 day'::interval
    )::date AS day
)
SELECT e.day
FROM expected e
LEFT JOIN gate_audit_log_hmac h ON h.digest_date = e.day
WHERE h.id IS NULL;

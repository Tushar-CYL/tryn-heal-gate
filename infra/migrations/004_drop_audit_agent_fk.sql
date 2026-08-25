-- 004_drop_audit_agent_fk.sql
-- The gate_audit_log.agent_id foreign key to agents(id) rejects audit rows
-- for agents that are not in the registry — precisely the highest-value
-- security events (an unknown / unregistered / deregistered agent being
-- blocked). The audit log is an independent, append-only record and must
-- capture every decision regardless of registry membership.
--
-- Drop the constraint if it exists (idempotent). The idx_audit_agent_created
-- index on agent_id is retained for lookups.

ALTER TABLE gate_audit_log DROP CONSTRAINT IF EXISTS gate_audit_log_agent_id_fkey;

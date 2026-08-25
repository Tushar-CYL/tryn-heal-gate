-- =============================================================================
-- Tryn-Observed — Initial schema (Phase 1)
-- Maps to master doc §9.1
-- Loaded automatically by Postgres entrypoint via /docker-entrypoint-initdb.d/
-- =============================================================================

-- Required for gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- -----------------------------------------------------------------------------
-- Agent registry
-- -----------------------------------------------------------------------------
CREATE TABLE agents (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name             VARCHAR(255) NOT NULL,
    owner_email      VARCHAR(255) NOT NULL,
    purpose_text     TEXT NOT NULL,
    purpose_vec_id   VARCHAR(255) NOT NULL,                -- Qdrant vector ID
    baseline_vec_id  VARCHAR(255),                         -- Qdrant behavioral baseline ID
    status           VARCHAR(20) DEFAULT 'active',         -- active/suspended/under_review
    trust_score      FLOAT DEFAULT 1.0,
    mtls_cert_id     VARCHAR(255),                         -- Vault PKI cert ID
    allowed_resources JSONB DEFAULT '[]'::jsonb,
    created_at       TIMESTAMPTZ DEFAULT NOW(),
    updated_at       TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_agents_status      ON agents (status);
CREATE INDEX idx_agents_owner_email ON agents (owner_email);

-- -----------------------------------------------------------------------------
-- Gate audit log (immutable — no UPDATE, no DELETE)
-- Enforce immutability at the application role layer (no DELETE privilege
-- granted to the tryn service account; see init scripts).
-- -----------------------------------------------------------------------------
CREATE TABLE gate_audit_log (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id      UUID NOT NULL,
    -- NB: intentionally NOT a foreign key to agents(id). The audit log must
    -- record every decision — including blocks against unknown / unregistered
    -- agents, which are the most security-relevant events. A FK here would
    -- reject exactly those rows. agent_id is still indexed for lookups.
    agent_id        UUID NOT NULL,
    resource        TEXT NOT NULL,
    action          VARCHAR(50) NOT NULL,
    request_text    TEXT,
    decision        VARCHAR(20) NOT NULL,                  -- approve/block/escalate
    risk_score      FLOAT NOT NULL,
    semantic_flag   BOOLEAN DEFAULT FALSE,
    drift_flag      BOOLEAN DEFAULT FALSE,
    collusion_flag  BOOLEAN DEFAULT FALSE,
    opa_result      VARCHAR(20),
    llm_called      BOOLEAN DEFAULT FALSE,
    approver_email  VARCHAR(255),
    scope           JSONB,
    time_box_min    INTEGER,
    otel_trace_id   VARCHAR(255),
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_audit_agent_created  ON gate_audit_log (agent_id, created_at DESC);
CREATE INDEX idx_audit_decision       ON gate_audit_log (decision);
CREATE INDEX idx_audit_request        ON gate_audit_log (request_id);
CREATE INDEX idx_audit_trace          ON gate_audit_log (otel_trace_id);

-- Enforce immutability at the role layer. The tryn service user gets no
-- UPDATE or DELETE privilege on this table. (Inserts are still permitted —
-- the whole point of an audit log.)
-- Note: GRANT/REVOKE is no-op in dev if tryn is the DB owner, but the role
-- layer matters in production where tryn is a dedicated service account.
DO $$
BEGIN
    EXECUTE 'REVOKE UPDATE, DELETE ON TABLE gate_audit_log FROM tryn';
EXCEPTION WHEN undefined_object THEN
    -- Role 'tryn' doesn't exist yet (this DO block runs at init time);
    -- the production init script will grant + revoke after creating the role.
    NULL;
END $$;

-- -----------------------------------------------------------------------------
-- Access policies (OPA Rego source of truth)
-- -----------------------------------------------------------------------------
CREATE TABLE policies (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name         VARCHAR(255) NOT NULL,
    rego_content TEXT NOT NULL,
    version      INTEGER DEFAULT 1,
    active       BOOLEAN DEFAULT TRUE,
    created_by   VARCHAR(255),
    created_at   TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_policies_active ON policies (active);

-- -----------------------------------------------------------------------------
-- Pipeline component registry
-- -----------------------------------------------------------------------------
CREATE TABLE pipeline_components (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    component_id    VARCHAR(255) UNIQUE NOT NULL,
    pipeline_id     VARCHAR(255) NOT NULL,
    name            VARCHAR(255),
    component_type  VARCHAR(50),
    input_schema    JSONB,
    output_schema   JSONB,
    health_endpoint VARCHAR(500),
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_components_pipeline ON pipeline_components (pipeline_id);

-- -----------------------------------------------------------------------------
-- Healing history
-- -----------------------------------------------------------------------------
CREATE TABLE healing_records (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    healing_id       UUID NOT NULL,
    component_id     VARCHAR(255) NOT NULL,
    pipeline_id      VARCHAR(255) NOT NULL,
    failure_category VARCHAR(50),
    rca_summary      TEXT,
    fix_action       JSONB,
    fix_memory_id    VARCHAR(255),                         -- Qdrant vector ID
    simulation_pass  BOOLEAN,
    success          BOOLEAN,
    duration_ms      INTEGER,
    before_snapshot  JSONB,
    otel_trace_id    VARCHAR(255),
    created_at       TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_healing_component ON healing_records (component_id, created_at DESC);
CREATE INDEX idx_healing_success   ON healing_records (success);
CREATE INDEX idx_healing_healing   ON healing_records (healing_id);

-- -----------------------------------------------------------------------------
-- Graph snapshots (checkpoint every 10 min — Phase 3)
-- -----------------------------------------------------------------------------
CREATE TABLE graph_snapshots (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    graph_json  JSONB NOT NULL,
    node_count  INTEGER,
    edge_count  INTEGER,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_snapshots_created ON graph_snapshots (created_at DESC);

-- -----------------------------------------------------------------------------
-- updated_at trigger for agents
-- -----------------------------------------------------------------------------
-- Use clock_timestamp() (wall-clock, advances within transactions) rather than
-- now() (transaction start time), otherwise an INSERT + UPDATE in the same
-- implicit transaction produces identical updated_at values and the trigger
-- appears broken.
CREATE OR REPLACE FUNCTION tryn_set_updated_at() RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = clock_timestamp();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_agents_updated_at
BEFORE UPDATE ON agents
FOR EACH ROW
EXECUTE FUNCTION tryn_set_updated_at();

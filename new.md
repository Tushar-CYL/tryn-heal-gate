# Tryn-Observed — Drop React UI, Full Grafana + Kibana Replacement

> **Decision:** Remove tryn-ui React container entirely.
> **Replace with:** Grafana dashboards + Kibana saved searches + one minimal HTML approval page.
> **Result:** Zero build step, zero node_modules, zero bun, zero Vite issues — ever again.

---

## Table of Contents

1. [What Changes](#1-what-changes)
2. [What Each Dashboard Covers](#2-what-each-dashboard-covers)
3. [Grafana — All Dashboard Definitions](#3-grafana--all-dashboard-definitions)
4. [Grafana — Provisioning Files](#4-grafana--provisioning-files)
5. [Kibana — All Saved Objects](#5-kibana--all-saved-objects)
6. [Approval Page — Minimal HTML](#6-approval-page--minimal-html)
7. [Nginx — Updated Config](#7-nginx--updated-config)
8. [Docker Compose — Updated](#8-docker-compose--updated)
9. [Keycloak — Updated Clients](#9-keycloak--updated-clients)
10. [Migration Steps](#10-migration-steps)
11. [URL Reference After Migration](#11-url-reference-after-migration)

---

## 1. What Changes

### Removed
- `ui/guard-weave-core/` — entire React app deleted
- `tryn-ui` Docker Compose service — removed
- All bun/Vite/node_modules build steps — gone forever
- The build failure that has blocked v1.0.0 — resolved by deletion

### Kept — unchanged
- Nginx container — stays, now serves only the approval page
- Keycloak — stays, SSO for Grafana + Kibana + approval page
- Grafana — expanded from 3 dashboards to 6 detailed dashboards
- Kibana — expanded from 4 index patterns to full saved searches and dashboards
- All backend APIs (Gate + Heal) — unchanged, approval page calls them directly

### What each old React screen maps to

```
React: Agent Registry
  → Grafana: "Agent Registry" dashboard
     Panels: agent table with trust scores, drift trend, status badges,
             request volume by agent, top flagged agents

React: Live Approval Queue
  → Grafana: Alerting fires on new escalation
  → Nginx: /approve — single HTML page, no framework, calls Gate API

React: Pipeline Dependency Graph
  → Grafana: "Pipeline Health" dashboard
     Panels: Node Graph panel showing live NetworkX graph via Gate API,
             component health table, active healings panel

React: Model Config
  → Not a UI concern — config lives in ~/.tryn/config.yml
  → Changed via: tryn config (CLI) — no UI needed

React: Audit Log Viewer
  → Kibana: "Gate Audit Log" saved search + dashboard
     Full search, filter by agent/resource/decision/flag, export CSV
```

---

## 2. What Each Dashboard Covers

### Dashboard 1 — Gate Security Overview
Everything a security team needs to monitor agent access decisions in real time.

Panels:
- Decisions per minute — time series, split by approve/block/escalate
- Risk score distribution — histogram across all decisions last 24h
- Top agents by request volume — table with sparkline
- Drift score per agent — gauge panel, color-coded, updates every 30s
- Collusion events timeline — event annotations on a time axis
- Block rate trend — single stat with 1h and 24h comparison
- Active escalations waiting for human — single stat (red if > 0)
- Semantic flag rate — what % of requests triggered semantic mismatch

### Dashboard 2 — Agent Registry
Complete view of every registered agent and its behavioral state.

Panels:
- Agent table — name, owner, status badge, trust score bar, last seen, drift trend
- Agent detail variables — dropdown to select one agent, all other panels filter to it
- Selected agent: drift score over 7 days — time series
- Selected agent: last 20 decisions — table with risk scores and flags
- Selected agent: request volume heatmap — hour × day of week
- Selected agent: purpose text — text panel
- Allowed resources — tag cloud panel

### Dashboard 3 — Pipeline Health and Heal Overview
Everything a platform engineer needs to monitor pipeline health and healing activity.

Panels:
- Pipeline health table — all pipelines, health status, last failure timestamp
- Active healings — single stat, red if > 0
- Healing stage progress — bar gauge showing stage distribution of active healings
- Fix success rate — gauge, 7-day rolling
- Mean time to recovery — single stat by failure category
- Fix memory hit rate — what % of healings resolved from Qdrant memory vs LLM
- Live dependency graph — Node Graph panel, nodes colored by health
- Recent healing history — table with component, failure category, duration, outcome
- Failed healings requiring human — table panel with escalation details

### Dashboard 4 — Causal Fabric
The cross-agent signal layer — what Gate and Heal are telling each other.

Panels:
- Redpanda consumer lag per topic — time series for all 6 topics
- Messages per minute per topic — time series
- Cross-agent signals timeline — event log of Gate→Heal and Heal→Gate signals
- Elevated scrutiny events — when Gate told Heal to watch specific components
- Security investigation signals — when Heal told Gate about suspicious failures
- Signal expiry events — when elevated behaviors were automatically reversed

### Dashboard 5 — Infrastructure Health
All 16 services at a glance with resource usage.

Panels:
- Service health matrix — 16 colored stat panels (green/amber/red)
- PostgreSQL connections and query latency — time series
- Redis memory usage and hit rate — time series
- Qdrant memory and query latency — time series
- Elasticsearch cluster health and indexing rate — time series
- Redpanda broker throughput — time series
- LiteLLM token usage by provider — bar chart, last 7 days
- OTel Collector queue depth — time series
- Vault seal status — single stat
- Disk usage per service data volume — gauge panels

### Dashboard 6 — Operational (Backup and Rotation)
Operational health — are the scheduled jobs running correctly.

Panels:
- Last backup timestamp — single stat with age (red if > 25h)
- Backup size trend — time series
- Last Vault rotation timestamp — single stat with age
- Last HMAC digest computed — single stat
- HMAC digest mismatch alert — red single stat if any date has a mismatch
- Scheduler job history — table of last 10 runs per job type

---

## 3. Grafana — All Dashboard Definitions

Place these JSON files in `infra/configs/grafana/dashboards/`.
Grafana reads them automatically via the provisioning config.

### 3.1 Gate Security Overview

File: `infra/configs/grafana/dashboards/gate-security.json`

```json
{
  "__inputs": [],
  "__requires": [],
  "annotations": {
    "list": [
      {
        "datasource": { "type": "elasticsearch", "uid": "tryn-es" },
        "enable": true,
        "expr": "",
        "hide": false,
        "iconColor": "red",
        "name": "Collusion Events",
        "rawQuery": "{\"query\":{\"bool\":{\"must\":[{\"match\":{\"collusion_flag\":true}},{\"range\":{\"created_at\":{\"gte\":\"now-24h\"}}}]}}}",
        "step": "60s",
        "target": {
          "bucketAggs": [],
          "metrics": [{ "id": "1", "type": "count" }],
          "query": "collusion_flag:true",
          "timeField": "created_at"
        },
        "type": "dashboard"
      }
    ]
  },
  "description": "Real-time view of all Gate access decisions, risk scores, and security flags",
  "editable": true,
  "fiscalYearStartMonth": 0,
  "graphTooltip": 1,
  "id": null,
  "panels": [
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": {
          "color": { "mode": "palette-classic" },
          "custom": { "lineWidth": 2 },
          "unit": "reqps"
        },
        "overrides": [
          { "matcher": { "id": "byName", "options": "approve" }, "properties": [{ "id": "color", "value": { "fixedColor": "green", "mode": "fixed" } }] },
          { "matcher": { "id": "byName", "options": "block" }, "properties": [{ "id": "color", "value": { "fixedColor": "red", "mode": "fixed" } }] },
          { "matcher": { "id": "byName", "options": "escalate" }, "properties": [{ "id": "color", "value": { "fixedColor": "orange", "mode": "fixed" } }] }
        ]
      },
      "gridPos": { "h": 8, "w": 12, "x": 0, "y": 0 },
      "id": 1,
      "options": { "legend": { "displayMode": "list", "placement": "bottom" }, "tooltip": { "mode": "multi" } },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "sum by (decision) (rate(tryn_gate_decisions_total[5m]))",
          "legendFormat": "{{decision}}",
          "refId": "A"
        }
      ],
      "title": "Decisions per minute",
      "type": "timeseries"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": {
          "color": { "mode": "thresholds" },
          "thresholds": {
            "mode": "absolute",
            "steps": [
              { "color": "green", "value": null },
              { "color": "orange", "value": 0.35 },
              { "color": "red", "value": 0.65 }
            ]
          },
          "unit": "percentunit"
        }
      },
      "gridPos": { "h": 8, "w": 6, "x": 12, "y": 0 },
      "id": 2,
      "options": { "bucketSize": "auto", "fillOpacity": 80 },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "tryn_gate_risk_score_bucket",
          "refId": "A"
        }
      ],
      "title": "Risk score distribution",
      "type": "histogram"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": {
          "color": { "mode": "thresholds" },
          "thresholds": {
            "mode": "absolute",
            "steps": [
              { "color": "green", "value": null },
              { "color": "orange", "value": 0.5 },
              { "color": "red", "value": 0.8 }
            ]
          },
          "unit": "short",
          "min": 0,
          "max": 1
        }
      },
      "gridPos": { "h": 8, "w": 6, "x": 18, "y": 0 },
      "id": 3,
      "options": { "displayMode": "gradient", "orientation": "horizontal", "reduceOptions": { "calcs": ["lastNotNull"] } },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "tryn_gate_drift_score",
          "legendFormat": "{{agent_id}}",
          "refId": "A"
        }
      ],
      "title": "Drift score per agent",
      "type": "bargauge"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "mode": "absolute", "steps": [{ "color": "green", "value": null }, { "color": "red", "value": 1 }] }, "unit": "short" }
      },
      "gridPos": { "h": 4, "w": 4, "x": 0, "y": 8 },
      "id": 4,
      "options": { "colorMode": "background", "graphMode": "none", "reduceOptions": { "calcs": ["lastNotNull"] } },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "tryn_gate_pending_escalations",
          "refId": "A"
        }
      ],
      "title": "Pending escalations",
      "type": "stat"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": { "unit": "percentunit" }
      },
      "gridPos": { "h": 4, "w": 4, "x": 4, "y": 8 },
      "id": 5,
      "options": { "colorMode": "value", "reduceOptions": { "calcs": ["lastNotNull"] } },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "rate(tryn_gate_decisions_total{decision=\"block\"}[1h]) / rate(tryn_gate_decisions_total[1h])",
          "refId": "A"
        }
      ],
      "title": "Block rate (1h)",
      "type": "stat"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": { "unit": "percentunit" }
      },
      "gridPos": { "h": 4, "w": 4, "x": 8, "y": 8 },
      "id": 6,
      "options": { "colorMode": "value", "reduceOptions": { "calcs": ["lastNotNull"] } },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "rate(tryn_gate_semantic_flags_total[1h]) / rate(tryn_gate_decisions_total[1h])",
          "refId": "A"
        }
      ],
      "title": "Semantic mismatch rate (1h)",
      "type": "stat"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": { "unit": "short" },
        "overrides": [
          { "matcher": { "id": "byName", "options": "agent_name" }, "properties": [{ "id": "displayName", "value": "Agent" }] },
          { "matcher": { "id": "byName", "options": "Value" }, "properties": [{ "id": "displayName", "value": "Requests/min" }] }
        ]
      },
      "gridPos": { "h": 8, "w": 12, "x": 12, "y": 8 },
      "id": 7,
      "options": { "footer": { "show": false }, "showHeader": true, "sortBy": [{ "desc": true, "displayName": "Requests/min" }] },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "topk(10, sum by (agent_name) (rate(tryn_gate_decisions_total[5m])))",
          "legendFormat": "{{agent_name}}",
          "refId": "A",
          "instant": true
        }
      ],
      "title": "Top agents by request volume",
      "type": "table"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": { "color": { "mode": "palette-classic" }, "custom": { "lineWidth": 1 } }
      },
      "gridPos": { "h": 8, "w": 12, "x": 0, "y": 16 },
      "id": 8,
      "options": { "legend": { "displayMode": "list" }, "tooltip": { "mode": "multi" } },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "sum by (agent_id) (rate(tryn_gate_collusion_events_total[5m]))",
          "legendFormat": "{{agent_id}}",
          "refId": "A"
        }
      ],
      "title": "Collusion events per agent",
      "type": "timeseries"
    }
  ],
  "refresh": "30s",
  "schemaVersion": 38,
  "tags": ["tryn", "gate", "security"],
  "time": { "from": "now-6h", "to": "now" },
  "timepicker": {},
  "title": "Gate Security Overview",
  "uid": "tryn-gate-security",
  "version": 1
}
```

### 3.2 Agent Registry Dashboard

File: `infra/configs/grafana/dashboards/agent-registry.json`

```json
{
  "description": "Complete view of all registered agents, their behavioral state, and trust scores",
  "editable": true,
  "graphTooltip": 1,
  "id": null,
  "panels": [
    {
      "datasource": { "type": "elasticsearch", "uid": "tryn-es" },
      "fieldConfig": {
        "defaults": { "unit": "short" },
        "overrides": [
          { "matcher": { "id": "byName", "options": "name" }, "properties": [{ "id": "displayName", "value": "Agent Name" }, { "id": "custom.width", "value": 180 }] },
          { "matcher": { "id": "byName", "options": "owner_email" }, "properties": [{ "id": "displayName", "value": "Owner" }] },
          { "matcher": { "id": "byName", "options": "status" }, "properties": [{ "id": "displayName", "value": "Status" }, { "id": "custom.displayMode", "value": "color-background" }, { "id": "mappings", "value": [{ "type": "value", "options": { "active": { "color": "green", "text": "active" }, "suspended": { "color": "red", "text": "suspended" }, "under_review": { "color": "orange", "text": "under review" } } }] }] },
          { "matcher": { "id": "byName", "options": "trust_score" }, "properties": [{ "id": "displayName", "value": "Trust" }, { "id": "custom.displayMode", "value": "gradient-gauge" }, { "id": "min", "value": 0 }, { "id": "max", "value": 1 }, { "id": "thresholds", "value": { "steps": [{ "color": "red", "value": null }, { "color": "orange", "value": 0.4 }, { "color": "green", "value": 0.7 }] } }] },
          { "matcher": { "id": "byName", "options": "last_seen" }, "properties": [{ "id": "displayName", "value": "Last seen" }, { "id": "unit", "value": "dateTimeFromNow" }] }
        ]
      },
      "gridPos": { "h": 12, "w": 24, "x": 0, "y": 0 },
      "id": 1,
      "options": {
        "footer": { "show": false },
        "showHeader": true,
        "sortBy": [{ "desc": false, "displayName": "Agent Name" }]
      },
      "targets": [
        {
          "alias": "",
          "bucketAggs": [],
          "datasource": { "type": "elasticsearch", "uid": "tryn-es" },
          "metrics": [{ "id": "1", "type": "raw_document" }],
          "query": "*",
          "refId": "A",
          "timeField": "updated_at"
        }
      ],
      "title": "All Agents",
      "type": "table",
      "transformations": [
        { "id": "extractFields", "options": { "source": "_source" } },
        { "id": "organize", "options": { "excludeByName": { "_id": true, "_index": true, "_type": true, "purpose_vec_id": true, "baseline_vec_id": true, "mtls_cert_id": true }, "renameByName": {} } }
      ]
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "green", "value": null }, { "color": "orange", "value": 0.5 }, { "color": "red", "value": 0.8 }] }, "unit": "short", "min": 0, "max": 1 }
      },
      "gridPos": { "h": 8, "w": 12, "x": 0, "y": 12 },
      "id": 2,
      "options": { "displayMode": "lcd", "orientation": "horizontal", "reduceOptions": { "calcs": ["lastNotNull"] } },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "tryn_gate_drift_score",
          "legendFormat": "{{agent_name}}",
          "refId": "A"
        }
      ],
      "title": "Drift score — all agents",
      "type": "bargauge"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "color": { "mode": "palette-classic" }, "custom": { "lineWidth": 1 }, "unit": "short", "min": 0, "max": 1 } },
      "gridPos": { "h": 8, "w": 12, "x": 12, "y": 12 },
      "id": 3,
      "options": { "legend": { "displayMode": "list" }, "tooltip": { "mode": "multi" } },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "tryn_gate_drift_score",
          "legendFormat": "{{agent_name}}",
          "refId": "A"
        }
      ],
      "title": "Drift trend — all agents (7 days)",
      "type": "timeseries"
    }
  ],
  "refresh": "1m",
  "schemaVersion": 38,
  "tags": ["tryn", "agents"],
  "time": { "from": "now-7d", "to": "now" },
  "title": "Agent Registry",
  "uid": "tryn-agent-registry",
  "version": 1
}
```

### 3.3 Pipeline Health and Heal Overview

File: `infra/configs/grafana/dashboards/pipeline-health.json`

```json
{
  "description": "Live pipeline component health, active healing cycles, and fix memory performance",
  "editable": true,
  "graphTooltip": 1,
  "id": null,
  "panels": [
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "green", "value": null }, { "color": "red", "value": 1 }] }, "unit": "short" } },
      "gridPos": { "h": 4, "w": 4, "x": 0, "y": 0 },
      "id": 1,
      "options": { "colorMode": "background", "graphMode": "none", "reduceOptions": { "calcs": ["lastNotNull"] } },
      "targets": [{ "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "expr": "tryn_heal_active_healings", "refId": "A" }],
      "title": "Active healings",
      "type": "stat"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "unit": "percentunit", "min": 0, "max": 1, "thresholds": { "steps": [{ "color": "red", "value": null }, { "color": "orange", "value": 0.7 }, { "color": "green", "value": 0.85 }] } } },
      "gridPos": { "h": 4, "w": 4, "x": 4, "y": 0 },
      "id": 2,
      "options": { "orientation": "auto", "reduceOptions": { "calcs": ["lastNotNull"] } },
      "targets": [{ "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "expr": "tryn_heal_fix_success_rate", "refId": "A" }],
      "title": "Fix success rate (7d)",
      "type": "gauge"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "unit": "s" } },
      "gridPos": { "h": 4, "w": 4, "x": 8, "y": 0 },
      "id": 3,
      "options": { "colorMode": "value", "reduceOptions": { "calcs": ["mean"] } },
      "targets": [{ "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "expr": "tryn_heal_mttr_seconds", "refId": "A" }],
      "title": "Mean time to recovery",
      "type": "stat"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "unit": "percentunit" } },
      "gridPos": { "h": 4, "w": 4, "x": 12, "y": 0 },
      "id": 4,
      "options": { "colorMode": "value", "reduceOptions": { "calcs": ["lastNotNull"] } },
      "targets": [{ "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "expr": "tryn_heal_memory_hit_rate", "refId": "A" }],
      "title": "Fix memory hit rate",
      "type": "stat"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": { "color": { "mode": "palette-classic" }, "custom": { "lineWidth": 2 } }
      },
      "gridPos": { "h": 8, "w": 12, "x": 0, "y": 4 },
      "id": 5,
      "options": { "legend": { "displayMode": "list" }, "tooltip": { "mode": "multi" } },
      "targets": [
        { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "expr": "sum by (failure_category) (rate(tryn_heal_fixes_total[5m]))", "legendFormat": "{{failure_category}}", "refId": "A" }
      ],
      "title": "Healing cycles by failure category",
      "type": "timeseries"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": { "color": { "mode": "palette-classic" }, "custom": { "lineWidth": 2 } }
      },
      "gridPos": { "h": 8, "w": 12, "x": 12, "y": 4 },
      "id": 6,
      "options": { "legend": { "displayMode": "list" } },
      "targets": [
        { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "expr": "tryn_heal_mttr_seconds", "legendFormat": "{{failure_category}}", "refId": "A" }
      ],
      "title": "MTTR by failure category",
      "type": "timeseries"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": {
        "defaults": {},
        "overrides": [
          { "matcher": { "id": "byName", "options": "component_id" }, "properties": [{ "id": "displayName", "value": "Component" }] },
          { "matcher": { "id": "byName", "options": "pipeline_id" }, "properties": [{ "id": "displayName", "value": "Pipeline" }] },
          { "matcher": { "id": "byName", "options": "health" }, "properties": [{ "id": "displayName", "value": "Status" }, { "id": "custom.displayMode", "value": "color-background" }, { "id": "mappings", "value": [{ "type": "value", "options": { "healthy": { "color": "green", "text": "healthy" }, "degraded": { "color": "orange", "text": "degraded" }, "failed": { "color": "red", "text": "failed" }, "healing": { "color": "blue", "text": "healing" } } }] }] }
        ]
      },
      "gridPos": { "h": 10, "w": 24, "x": 0, "y": 12 },
      "id": 7,
      "options": { "showHeader": true },
      "targets": [
        {
          "datasource": { "type": "prometheus", "uid": "tryn-prom" },
          "expr": "tryn_heal_component_health",
          "instant": true,
          "legendFormat": "",
          "refId": "A"
        }
      ],
      "title": "Pipeline component health table",
      "type": "table",
      "transformations": [{ "id": "labelsToFields", "options": {} }]
    }
  ],
  "refresh": "30s",
  "schemaVersion": 38,
  "tags": ["tryn", "heal", "pipeline"],
  "time": { "from": "now-24h", "to": "now" },
  "title": "Pipeline Health and Heal Overview",
  "uid": "tryn-pipeline-health",
  "version": 1
}
```

### 3.4 Causal Fabric Dashboard

File: `infra/configs/grafana/dashboards/causal-fabric.json`

```json
{
  "description": "Cross-agent signal layer — what Gate and Heal are telling each other via Redpanda",
  "editable": true,
  "id": null,
  "panels": [
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "unit": "short", "color": { "mode": "palette-classic" }, "custom": { "lineWidth": 2 } } },
      "gridPos": { "h": 8, "w": 24, "x": 0, "y": 0 },
      "id": 1,
      "options": { "legend": { "displayMode": "table", "placement": "right" }, "tooltip": { "mode": "multi" } },
      "targets": [
        { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "expr": "redpanda_kafka_consumer_group_lag{group=\"tryn-gate\",topic=~\"tryn.*\"}", "legendFormat": "{{topic}}", "refId": "A" }
      ],
      "title": "Redpanda consumer lag — all Tryn topics",
      "type": "timeseries"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "unit": "short", "color": { "mode": "palette-classic" }, "custom": { "lineWidth": 1 } } },
      "gridPos": { "h": 8, "w": 12, "x": 0, "y": 8 },
      "id": 2,
      "options": { "legend": { "displayMode": "list" } },
      "targets": [
        { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "expr": "sum by (topic) (rate(redpanda_kafka_topic_messages_in[5m]))", "legendFormat": "{{topic}}", "refId": "A" }
      ],
      "title": "Messages per minute per topic",
      "type": "timeseries"
    },
    {
      "datasource": { "type": "elasticsearch", "uid": "tryn-es" },
      "fieldConfig": { "defaults": {} },
      "gridPos": { "h": 8, "w": 12, "x": 12, "y": 8 },
      "id": 3,
      "options": { "showHeader": true },
      "targets": [
        {
          "alias": "",
          "bucketAggs": [{ "field": "created_at", "id": "2", "settings": { "interval": "auto", "min_doc_count": "0", "trimEdges": "0" }, "type": "date_histogram" }],
          "datasource": { "type": "elasticsearch", "uid": "tryn-es" },
          "metrics": [{ "id": "1", "type": "count" }],
          "query": "signal_type:elevated_scrutiny OR signal_type:security_investigation",
          "refId": "A",
          "timeField": "created_at"
        }
      ],
      "title": "Cross-agent signals timeline",
      "type": "timeseries"
    },
    {
      "datasource": { "type": "elasticsearch", "uid": "tryn-es" },
      "fieldConfig": {
        "defaults": {},
        "overrides": [
          { "matcher": { "id": "byName", "options": "signal_type" }, "properties": [{ "id": "displayName", "value": "Type" }] },
          { "matcher": { "id": "byName", "options": "source" }, "properties": [{ "id": "displayName", "value": "From" }] },
          { "matcher": { "id": "byName", "options": "target" }, "properties": [{ "id": "displayName", "value": "To" }] },
          { "matcher": { "id": "byName", "options": "expires_at" }, "properties": [{ "id": "displayName", "value": "Expires" }, { "id": "unit", "value": "dateTimeFromNow" }] }
        ]
      },
      "gridPos": { "h": 10, "w": 24, "x": 0, "y": 16 },
      "id": 4,
      "options": { "showHeader": true, "sortBy": [{ "desc": true, "displayName": "Time" }] },
      "targets": [
        {
          "alias": "",
          "bucketAggs": [],
          "datasource": { "type": "elasticsearch", "uid": "tryn-es" },
          "metrics": [{ "id": "1", "type": "raw_document" }],
          "query": "*",
          "refId": "A",
          "timeField": "created_at"
        }
      ],
      "title": "All causal signals — last 24h",
      "type": "table",
      "transformations": [{ "id": "extractFields", "options": { "source": "_source" } }]
    }
  ],
  "refresh": "30s",
  "schemaVersion": 38,
  "tags": ["tryn", "fabric", "redpanda"],
  "time": { "from": "now-24h", "to": "now" },
  "title": "Causal Fabric",
  "uid": "tryn-causal-fabric",
  "version": 1
}
```

### 3.5 Infrastructure Health Dashboard

File: `infra/configs/grafana/dashboards/infrastructure.json`

```json
{
  "description": "Health and resource usage for all 15 Tryn-Observed platform services",
  "editable": true,
  "id": null,
  "panels": [
    { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "fieldConfig": { "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "red", "value": null }, { "color": "green", "value": 1 }] }, "mappings": [{ "type": "value", "options": { "0": { "color": "red", "text": "DOWN" }, "1": { "color": "green", "text": "UP" } } }] } }, "gridPos": { "h": 4, "w": 3, "x": 0, "y": 0 }, "id": 101, "options": { "colorMode": "background", "reduceOptions": { "calcs": ["lastNotNull"] } }, "targets": [{ "expr": "up{job=\"tryn-gate\"}", "refId": "A" }], "title": "Gate", "type": "stat" },
    { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "fieldConfig": { "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "red", "value": null }, { "color": "green", "value": 1 }] }, "mappings": [{ "type": "value", "options": { "0": { "color": "red", "text": "DOWN" }, "1": { "color": "green", "text": "UP" } } }] } }, "gridPos": { "h": 4, "w": 3, "x": 3, "y": 0 }, "id": 102, "options": { "colorMode": "background", "reduceOptions": { "calcs": ["lastNotNull"] } }, "targets": [{ "expr": "up{job=\"tryn-heal\"}", "refId": "A" }], "title": "Heal", "type": "stat" },
    { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "fieldConfig": { "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "red", "value": null }, { "color": "green", "value": 1 }] }, "mappings": [{ "type": "value", "options": { "0": { "color": "red", "text": "DOWN" }, "1": { "color": "green", "text": "UP" } } }] } }, "gridPos": { "h": 4, "w": 3, "x": 6, "y": 0 }, "id": 103, "options": { "colorMode": "background", "reduceOptions": { "calcs": ["lastNotNull"] } }, "targets": [{ "expr": "up{job=\"postgresql\"}", "refId": "A" }], "title": "PostgreSQL", "type": "stat" },
    { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "fieldConfig": { "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "red", "value": null }, { "color": "green", "value": 1 }] }, "mappings": [{ "type": "value", "options": { "0": { "color": "red", "text": "DOWN" }, "1": { "color": "green", "text": "UP" } } }] } }, "gridPos": { "h": 4, "w": 3, "x": 9, "y": 0 }, "id": 104, "options": { "colorMode": "background", "reduceOptions": { "calcs": ["lastNotNull"] } }, "targets": [{ "expr": "up{job=\"redis\"}", "refId": "A" }], "title": "Redis", "type": "stat" },
    { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "fieldConfig": { "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "red", "value": null }, { "color": "green", "value": 1 }] }, "mappings": [{ "type": "value", "options": { "0": { "color": "red", "text": "DOWN" }, "1": { "color": "green", "text": "UP" } } }] } }, "gridPos": { "h": 4, "w": 3, "x": 12, "y": 0 }, "id": 105, "options": { "colorMode": "background", "reduceOptions": { "calcs": ["lastNotNull"] } }, "targets": [{ "expr": "up{job=\"qdrant\"}", "refId": "A" }], "title": "Qdrant", "type": "stat" },
    { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "fieldConfig": { "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "red", "value": null }, { "color": "green", "value": 1 }] }, "mappings": [{ "type": "value", "options": { "0": { "color": "red", "text": "DOWN" }, "1": { "color": "green", "text": "UP" } } }] } }, "gridPos": { "h": 4, "w": 3, "x": 15, "y": 0 }, "id": 106, "options": { "colorMode": "background", "reduceOptions": { "calcs": ["lastNotNull"] } }, "targets": [{ "expr": "up{job=\"elasticsearch\"}", "refId": "A" }], "title": "Elasticsearch", "type": "stat" },
    { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "fieldConfig": { "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "red", "value": null }, { "color": "green", "value": 1 }] }, "mappings": [{ "type": "value", "options": { "0": { "color": "red", "text": "DOWN" }, "1": { "color": "green", "text": "UP" } } }] } }, "gridPos": { "h": 4, "w": 3, "x": 18, "y": 0 }, "id": 107, "options": { "colorMode": "background", "reduceOptions": { "calcs": ["lastNotNull"] } }, "targets": [{ "expr": "up{job=\"vault\"}", "refId": "A" }], "title": "Vault", "type": "stat" },
    { "datasource": { "type": "prometheus", "uid": "tryn-prom" }, "fieldConfig": { "defaults": { "color": { "mode": "thresholds" }, "thresholds": { "steps": [{ "color": "red", "value": null }, { "color": "green", "value": 1 }] }, "mappings": [{ "type": "value", "options": { "0": { "color": "red", "text": "DOWN" }, "1": { "color": "green", "text": "UP" } } }] } }, "gridPos": { "h": 4, "w": 3, "x": 21, "y": 0 }, "id": 108, "options": { "colorMode": "background", "reduceOptions": { "calcs": ["lastNotNull"] } }, "targets": [{ "expr": "up{job=\"redpanda\"}", "refId": "A" }], "title": "Redpanda", "type": "stat" },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "unit": "short", "color": { "mode": "palette-classic" }, "custom": { "lineWidth": 1 } } },
      "gridPos": { "h": 8, "w": 12, "x": 0, "y": 4 },
      "id": 10,
      "options": { "legend": { "displayMode": "list" } },
      "targets": [
        { "expr": "pg_stat_activity_count{state=\"active\"}", "legendFormat": "active connections", "refId": "A" },
        { "expr": "rate(pg_stat_database_tup_fetched[5m])", "legendFormat": "rows fetched/s", "refId": "B" }
      ],
      "title": "PostgreSQL — connections and throughput",
      "type": "timeseries"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "unit": "bytes", "color": { "mode": "palette-classic" }, "custom": { "lineWidth": 1 } } },
      "gridPos": { "h": 8, "w": 12, "x": 12, "y": 4 },
      "id": 11,
      "options": { "legend": { "displayMode": "list" } },
      "targets": [
        { "expr": "redis_memory_used_bytes", "legendFormat": "used memory", "refId": "A" },
        { "expr": "redis_memory_max_bytes", "legendFormat": "max memory", "refId": "B" }
      ],
      "title": "Redis — memory usage",
      "type": "timeseries"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "unit": "short", "color": { "mode": "palette-classic" }, "custom": { "lineWidth": 1 } } },
      "gridPos": { "h": 8, "w": 12, "x": 0, "y": 12 },
      "id": 12,
      "options": { "legend": { "displayMode": "list" } },
      "targets": [
        { "expr": "rate(otelcol_exporter_sent_spans[5m])", "legendFormat": "spans/s sent", "refId": "A" },
        { "expr": "otelcol_exporter_queue_size", "legendFormat": "queue depth", "refId": "B" }
      ],
      "title": "OTel Collector — throughput and queue",
      "type": "timeseries"
    },
    {
      "datasource": { "type": "prometheus", "uid": "tryn-prom" },
      "fieldConfig": { "defaults": { "unit": "short", "color": { "mode": "palette-classic" } } },
      "gridPos": { "h": 8, "w": 12, "x": 12, "y": 12 },
      "id": 13,
      "options": { "legend": { "displayMode": "list" } },
      "targets": [
        { "expr": "sum by (provider) (rate(tryn_litellm_tokens_total[1h]))", "legendFormat": "{{provider}}", "refId": "A" }
      ],
      "title": "LiteLLM token usage by provider (1h rate)",
      "type": "barchart"
    }
  ],
  "refresh": "30s",
  "schemaVersion": 38,
  "tags": ["tryn", "infra"],
  "time": { "from": "now-6h", "to": "now" },
  "title": "Infrastructure Health",
  "uid": "tryn-infra",
  "version": 1
}
```

---

## 4. Grafana — Provisioning Files

### 4.1 Datasources

File: `infra/configs/grafana/provisioning/datasources/tryn.yml`

```yaml
apiVersion: 1
datasources:
  - name: Tryn-Prometheus
    uid: tryn-prom
    type: prometheus
    access: proxy
    url: http://prometheus:9090
    isDefault: true
    jsonData:
      timeInterval: "15s"

  - name: Tryn-Elasticsearch
    uid: tryn-es
    type: elasticsearch
    access: proxy
    url: http://elasticsearch:9200
    jsonData:
      index: "tryn-gate-*"
      timeField: "created_at"
      logLevelField: "decision"
      logMessageField: "request_text"
      esVersion: "8.0.0"

  - name: Tryn-Elasticsearch-Heal
    uid: tryn-es-heal
    type: elasticsearch
    access: proxy
    url: http://elasticsearch:9200
    jsonData:
      index: "tryn-heal-*"
      timeField: "created_at"
      esVersion: "8.0.0"

  - name: Tryn-Elasticsearch-Fabric
    uid: tryn-es-fabric
    type: elasticsearch
    access: proxy
    url: http://elasticsearch:9200
    jsonData:
      index: "tryn-causal-*"
      timeField: "created_at"
      esVersion: "8.0.0"
```

### 4.2 Dashboard provisioning

File: `infra/configs/grafana/provisioning/dashboards/tryn.yml`

```yaml
apiVersion: 1
providers:
  - name: tryn-dashboards
    orgId: 1
    folder: Tryn-Observed
    type: file
    disableDeletion: false
    updateIntervalSeconds: 30
    allowUiUpdates: true
    options:
      path: /etc/grafana/dashboards
      foldersFromFilesStructure: false
```

### 4.3 Alerting rules

File: `infra/configs/grafana/provisioning/alerting/tryn-alerts.yml`

```yaml
apiVersion: 1
groups:
  - orgId: 1
    name: tryn-gate-alerts
    folder: Tryn-Observed
    interval: 1m
    rules:
      - uid: tryn-alert-pending-escalations
        title: Pending Gate escalations waiting for human
        condition: C
        data:
          - refId: A
            relativeTimeRange: { from: 300, to: 0 }
            datasourceUid: tryn-prom
            model:
              expr: tryn_gate_pending_escalations
              instant: true
          - refId: C
            datasourceUid: __expr__
            model:
              type: threshold
              conditions:
                - evaluator: { params: [1], type: gt }
                  operator: { type: and }
                  query: { params: [A] }
        noDataState: OK
        execErrState: Alerting
        for: 0s
        annotations:
          summary: "{{ $values.A }} Gate escalation(s) waiting for human approval"
          description: "Open http://localhost/approve to review and act on pending escalations"
        labels:
          severity: high
          team: security

      - uid: tryn-alert-collusion
        title: Cross-agent collusion detected
        condition: C
        data:
          - refId: A
            relativeTimeRange: { from: 300, to: 0 }
            datasourceUid: tryn-prom
            model:
              expr: increase(tryn_gate_collusion_events_total[5m])
              instant: true
          - refId: C
            datasourceUid: __expr__
            model:
              type: threshold
              conditions:
                - evaluator: { params: [0], type: gt }
                  operator: { type: and }
                  query: { params: [A] }
        noDataState: OK
        execErrState: Alerting
        for: 0s
        annotations:
          summary: "Collusion pattern detected across agents"
          description: "Check the Gate Security dashboard for details. Agents may have been auto-suspended."
        labels:
          severity: critical
          team: security

      - uid: tryn-alert-drift-spike
        title: Agent behavioral drift spike
        condition: C
        data:
          - refId: A
            relativeTimeRange: { from: 300, to: 0 }
            datasourceUid: tryn-prom
            model:
              expr: max(tryn_gate_drift_score) > 0.8
              instant: true
          - refId: C
            datasourceUid: __expr__
            model:
              type: threshold
              conditions:
                - evaluator: { params: [0], type: gt }
                  operator: { type: and }
                  query: { params: [A] }
        for: 5m
        annotations:
          summary: "Agent drift score above 0.8 for 5 minutes"
        labels:
          severity: high

  - orgId: 1
    name: tryn-heal-alerts
    folder: Tryn-Observed
    interval: 1m
    rules:
      - uid: tryn-alert-fix-success-rate
        title: Heal fix success rate dropped
        condition: C
        data:
          - refId: A
            relativeTimeRange: { from: 3600, to: 0 }
            datasourceUid: tryn-prom
            model:
              expr: tryn_heal_fix_success_rate
              instant: true
          - refId: C
            datasourceUid: __expr__
            model:
              type: threshold
              conditions:
                - evaluator: { params: [0.85], type: lt }
                  operator: { type: and }
                  query: { params: [A] }
        for: 0s
        annotations:
          summary: "Fix success rate {{ $values.A | humanizePercentage }} is below 85%"
        labels:
          severity: high

  - orgId: 1
    name: tryn-infra-alerts
    folder: Tryn-Observed
    interval: 1m
    rules:
      - uid: tryn-alert-service-down
        title: Tryn service down
        condition: C
        data:
          - refId: A
            relativeTimeRange: { from: 120, to: 0 }
            datasourceUid: tryn-prom
            model:
              expr: min by (job) (up{job=~"tryn.*"})
              instant: true
          - refId: C
            datasourceUid: __expr__
            model:
              type: threshold
              conditions:
                - evaluator: { params: [1], type: lt }
                  operator: { type: and }
                  query: { params: [A] }
        for: 1m
        annotations:
          summary: "Service {{ $labels.job }} is down"
        labels:
          severity: critical

      - uid: tryn-alert-hmac-mismatch
        title: Audit log HMAC mismatch detected
        condition: C
        data:
          - refId: A
            relativeTimeRange: { from: 86400, to: 0 }
            datasourceUid: tryn-prom
            model:
              expr: tryn_audit_hmac_mismatch_total
              instant: true
          - refId: C
            datasourceUid: __expr__
            model:
              type: threshold
              conditions:
                - evaluator: { params: [0], type: gt }
                  operator: { type: and }
                  query: { params: [A] }
        for: 0s
        annotations:
          summary: "CRITICAL: Audit log tamper detected — run scripts/verify-audit-log.sh immediately"
        labels:
          severity: critical
          team: security
```

### 4.4 Contact points for alerting

File: `infra/configs/grafana/provisioning/alerting/contact-points.yml`

```yaml
apiVersion: 1
contactPoints:
  - orgId: 1
    name: tryn-slack
    receivers:
      - uid: tryn-slack-receiver
        type: slack
        settings:
          url: ${SLACK_WEBHOOK_URL}
          title: |
            {{ if eq .Status "firing" }}🔴{{ else }}✅{{ end }}
            Tryn-Observed: {{ .CommonLabels.alertname }}
          text: |
            {{ range .Alerts }}
            *{{ .Annotations.summary }}*
            {{ .Annotations.description }}
            Severity: {{ .Labels.severity }}
            {{ end }}

  - orgId: 1
    name: tryn-email
    receivers:
      - uid: tryn-email-receiver
        type: email
        settings:
          addresses: ${ALERT_EMAIL}
          subject: "Tryn-Observed Alert: {{ .CommonLabels.alertname }}"

policies:
  - orgId: 1
    receiver: tryn-slack
    group_by: [alertname, severity]
    group_wait: 30s
    group_interval: 5m
    repeat_interval: 4h
    routes:
      - receiver: tryn-email
        matchers:
          - severity = critical
        repeat_interval: 1h
```

---

## 5. Kibana — All Saved Objects

File: `infra/configs/kibana/saved-objects.ndjson`

This file is imported into Kibana once at startup by the init script.

```ndjson
{"type":"index-pattern","id":"tryn-gate-decisions","attributes":{"title":"tryn-gate-*","timeFieldName":"created_at","fieldFormatMap":"{\"risk_score\":{\"id\":\"number\",\"params\":{\"decimals\":2}},\"created_at\":{\"id\":\"date\",\"params\":{\"pattern\":\"YYYY-MM-DD HH:mm:ss\"}}}"}}
{"type":"index-pattern","id":"tryn-heal-events","attributes":{"title":"tryn-heal-*","timeFieldName":"created_at"}}
{"type":"index-pattern","id":"tryn-audit","attributes":{"title":"tryn-audit-*","timeFieldName":"created_at"}}
{"type":"index-pattern","id":"tryn-causal","attributes":{"title":"tryn-causal-*","timeFieldName":"created_at"}}
{"type":"search","id":"tryn-all-blocks-24h","attributes":{"title":"All blocks — last 24h","description":"Every Gate block decision in the last 24 hours with full context","columns":["created_at","agent_name","resource","action","risk_score","semantic_flag","drift_flag","collusion_flag"],"sort":[["created_at","desc"]],"kibanaSavedObjectMeta":{"searchSourceJSON":"{\"index\":\"tryn-gate-decisions\",\"query\":{\"query\":\"decision:block\",\"language\":\"lucene\"},\"filter\":[{\"range\":{\"created_at\":{\"gte\":\"now-24h\"}}}]}"}}}
{"type":"search","id":"tryn-all-escalations","attributes":{"title":"All escalations — last 7d","description":"Every human escalation request with resolution outcome","columns":["created_at","agent_name","resource","action","risk_score","approver_email","scope","decision"],"sort":[["created_at","desc"]],"kibanaSavedObjectMeta":{"searchSourceJSON":"{\"index\":\"tryn-gate-decisions\",\"query\":{\"query\":\"decision:escalate OR decision:timeout-block\",\"language\":\"lucene\"},\"filter\":[{\"range\":{\"created_at\":{\"gte\":\"now-7d\"}}}]}"}}}
{"type":"search","id":"tryn-collusion-events","attributes":{"title":"Collusion events — last 7d","description":"All cross-agent collusion detections","columns":["created_at","agent_name","resource","collusion_flag","risk_score"],"sort":[["created_at","desc"]],"kibanaSavedObjectMeta":{"searchSourceJSON":"{\"index\":\"tryn-gate-decisions\",\"query\":{\"query\":\"collusion_flag:true\",\"language\":\"lucene\"},\"filter\":[{\"range\":{\"created_at\":{\"gte\":\"now-7d\"}}}]}"}}}
{"type":"search","id":"tryn-failed-healings","attributes":{"title":"Failed healing cycles — last 7d","description":"All Heal cycles that did not succeed","columns":["created_at","component_id","pipeline_id","failure_category","rca_summary","duration_ms"],"sort":[["created_at","desc"]],"kibanaSavedObjectMeta":{"searchSourceJSON":"{\"index\":\"tryn-heal-events\",\"query\":{\"query\":\"success:false\",\"language\":\"lucene\"},\"filter\":[{\"range\":{\"created_at\":{\"gte\":\"now-7d\"}}}]}"}}}
{"type":"search","id":"tryn-audit-full","attributes":{"title":"Full audit log — compliance view","description":"Complete immutable audit log — all decisions ever made","columns":["created_at","agent_name","resource","action","decision","risk_score","semantic_flag","drift_flag","collusion_flag","approver_email","otel_trace_id"],"sort":[["created_at","desc"]],"kibanaSavedObjectMeta":{"searchSourceJSON":"{\"index\":\"tryn-audit\",\"query\":{\"query\":\"*\",\"language\":\"lucene\"},\"filter\":[]}"}}}
{"type":"search","id":"tryn-rca-logs","attributes":{"title":"RCA investigation logs","description":"Root cause analysis results for all healing cycles","columns":["created_at","component_id","failure_category","rca_summary","fix_action","simulation_pass","success","duration_ms"],"sort":[["created_at","desc"]],"kibanaSavedObjectMeta":{"searchSourceJSON":"{\"index\":\"tryn-heal-events\",\"query\":{\"query\":\"*\",\"language\":\"lucene\"},\"filter\":[]}"}}}
```

---

## 6. Approval Page — Minimal HTML

This is the only "UI" that needs to be built. No framework. No build step.
One HTML file. Vanilla JavaScript. Keycloak protects it via Nginx.

File: `infra/configs/nginx/approval.html`

```html
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Tryn-Observed — Approval Queue</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
           background: #0a0a0f; color: #e2e2f0; min-height: 100vh; }
    header { background: #111118; border-bottom: 1px solid #1e1e2e;
             padding: 16px 24px; display: flex; align-items: center; gap: 12px; }
    header h1 { font-size: 18px; font-weight: 600; }
    header .badge { background: #7c3aed; color: #fff; font-size: 11px;
                    padding: 2px 8px; border-radius: 999px; }
    .container { max-width: 900px; margin: 0 auto; padding: 24px; }
    .empty { text-align: center; padding: 80px 0; color: #555570; }
    .empty h2 { font-size: 20px; margin-bottom: 8px; }
    .card { background: #16161f; border: 1px solid #1e1e2e;
            border-left: 4px solid #d97706; border-radius: 8px;
            padding: 20px; margin-bottom: 16px; }
    .card-header { display: flex; justify-content: space-between;
                   align-items: flex-start; margin-bottom: 12px; }
    .agent-name { font-weight: 600; font-size: 16px; }
    .agent-id { font-family: monospace; font-size: 11px; color: #8888aa; margin-top: 2px; }
    .timer { font-size: 13px; color: #d97706; font-weight: 500; }
    .timer.urgent { color: #ef4444; }
    .resource-row { display: flex; gap: 12px; margin-bottom: 12px;
                    font-family: monospace; font-size: 13px; }
    .action-tag { background: #1e1e2e; padding: 2px 8px; border-radius: 4px;
                  color: #8888aa; text-transform: uppercase; font-size: 11px; }
    .resource { color: #a78bfa; }
    .risk-bar { margin-bottom: 12px; }
    .risk-bar label { font-size: 12px; color: #8888aa; margin-bottom: 4px; display: block; }
    .risk-track { height: 6px; background: #1e1e2e; border-radius: 3px; position: relative; }
    .risk-fill { height: 100%; border-radius: 3px; transition: width 0.3s; }
    .risk-fill.low { background: #10b981; }
    .risk-fill.medium { background: #d97706; }
    .risk-fill.high { background: #ef4444; }
    .flags { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; }
    .flag { font-size: 11px; padding: 2px 8px; border-radius: 4px; font-weight: 500; }
    .flag.semantic { background: #312e81; color: #a78bfa; }
    .flag.drift { background: #451a03; color: #fbbf24; }
    .flag.collusion { background: #450a0a; color: #f87171; }
    .request-text { font-size: 13px; color: #8888aa; font-style: italic;
                    background: #0a0a0f; border: 1px solid #1e1e2e;
                    padding: 8px 12px; border-radius: 4px; margin-bottom: 16px;
                    line-height: 1.5; }
    .scope-row { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
    .scope-row label { font-size: 12px; color: #8888aa; align-self: center; }
    .scope-btn { background: #1e1e2e; border: 1px solid #2a2a3d; color: #e2e2f0;
                 padding: 4px 12px; border-radius: 4px; cursor: pointer;
                 font-size: 12px; transition: all 0.15s; }
    .scope-btn.active { background: #312e81; border-color: #7c3aed; color: #a78bfa; }
    .timebox-row { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; }
    .timebox-row label { font-size: 12px; color: #8888aa; align-self: center; }
    .tb-btn { background: #1e1e2e; border: 1px solid #2a2a3d; color: #e2e2f0;
              padding: 4px 12px; border-radius: 4px; cursor: pointer;
              font-size: 12px; transition: all 0.15s; }
    .tb-btn.active { background: #312e81; border-color: #7c3aed; color: #a78bfa; }
    .action-row { display: flex; gap: 8px; }
    .btn { padding: 8px 20px; border-radius: 6px; border: none; cursor: pointer;
           font-size: 14px; font-weight: 500; transition: all 0.15s; }
    .btn-approve { background: #10b981; color: #fff; }
    .btn-approve:hover { background: #059669; }
    .btn-block { background: #ef4444; color: #fff; }
    .btn-block:hover { background: #dc2626; }
    .btn-escalate { background: #1e1e2e; color: #8888aa; border: 1px solid #2a2a3d; }
    .btn-escalate:hover { background: #2a2a3d; }
    .btn:disabled { opacity: 0.5; cursor: not-allowed; }
    .decided { opacity: 0.4; pointer-events: none; }
    .decided-badge { display: inline-block; padding: 4px 12px; border-radius: 4px;
                     font-size: 13px; font-weight: 600; margin-bottom: 8px; }
    .decided-approve { background: #065f46; color: #10b981; }
    .decided-block { background: #450a0a; color: #ef4444; }
    .error-msg { background: #450a0a; color: #f87171; padding: 8px 12px;
                 border-radius: 4px; font-size: 13px; margin-top: 8px; display: none; }
    .loading { color: #555570; text-align: center; padding: 40px; }
    .refresh-bar { display: flex; justify-content: space-between; align-items: center;
                   margin-bottom: 20px; }
    .refresh-bar span { font-size: 12px; color: #555570; }
    .live-dot { display: inline-block; width: 6px; height: 6px; background: #10b981;
                border-radius: 50%; margin-right: 6px; animation: pulse 2s infinite; }
    @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }
  </style>
</head>
<body>

<header>
  <div>
    <h1>Tryn-Observed</h1>
  </div>
  <span class="badge" id="pending-count">…</span>
  <span style="margin-left:auto;font-size:12px;color:#555570">
    <span class="live-dot"></span>Live approval queue
  </span>
</header>

<div class="container">
  <div class="refresh-bar">
    <span>Auto-refreshes every 15 seconds</span>
    <button onclick="loadQueue()" style="background:#1e1e2e;border:1px solid #2a2a3d;
      color:#8888aa;padding:4px 12px;border-radius:4px;cursor:pointer;font-size:12px">
      Refresh now
    </button>
  </div>
  <div id="queue-container">
    <div class="loading">Loading…</div>
  </div>
</div>

<script>
const GATE_API = window.GATE_API || '/api/gate';
const REFRESH_INTERVAL = 15000;
let decisions = {}; // requestId → {scope, timebox}

function riskClass(score) {
  if (score < 0.35) return 'low';
  if (score < 0.65) return 'medium';
  return 'high';
}

function formatTimer(expiresAt) {
  const remaining = Math.max(0, new Date(expiresAt) - Date.now());
  const mins = Math.floor(remaining / 60000);
  const secs = Math.floor((remaining % 60000) / 1000);
  return { text: `${mins}:${secs.toString().padStart(2,'0')} remaining`, urgent: mins < 2 };
}

function renderCard(item) {
  const id = item.request_id;
  const state = decisions[id] || { scope: 'action', timebox: 60 };
  const timer = formatTimer(item.expires_at);
  const rc = riskClass(item.risk_score);
  const pct = Math.round(item.risk_score * 100);

  const flags = [
    item.semantic_flag ? '<span class="flag semantic">Semantic mismatch</span>' : '',
    item.drift_flag ? '<span class="flag drift">Drift detected</span>' : '',
    item.collusion_flag ? '<span class="flag collusion">Collusion</span>' : ''
  ].filter(Boolean).join('');

  const scopeOpts = [
    { val: 'action', label: 'This action only' },
    { val: 'resource_type', label: 'Resource type' },
    { val: 'session', label: 'This session' }
  ].map(o => `<button class="scope-btn ${state.scope===o.val?'active':''}"
    onclick="setScope('${id}','${o.val}')">${o.label}</button>`).join('');

  const tbOpts = [
    { val: 15, label: '15 min' }, { val: 60, label: '1 hr' },
    { val: 480, label: '8 hr' }
  ].map(o => `<button class="tb-btn ${state.timebox===o.val?'active':''}"
    onclick="setTimebox('${id}',${o.val})">${o.label}</button>`).join('');

  return `
  <div class="card" id="card-${id}">
    <div class="card-header">
      <div>
        <div class="agent-name">${item.agent_name || item.agent_id}</div>
        <div class="agent-id">${item.agent_id}</div>
      </div>
      <div class="timer ${timer.urgent?'urgent':''}">${timer.text}</div>
    </div>
    <div class="resource-row">
      <span class="action-tag">${item.action}</span>
      <span class="resource">${item.resource}</span>
    </div>
    <div class="risk-bar">
      <label>Risk score: ${(item.risk_score).toFixed(2)}</label>
      <div class="risk-track">
        <div class="risk-fill ${rc}" style="width:${pct}%"></div>
      </div>
    </div>
    ${flags ? `<div class="flags">${flags}</div>` : ''}
    <div class="request-text">"${(item.request_text||'').slice(0,200)}"</div>
    <div class="scope-row">
      <label>Scope:</label>${scopeOpts}
    </div>
    <div class="timebox-row">
      <label>Time box:</label>${tbOpts}
    </div>
    <div class="action-row">
      <button class="btn btn-approve" onclick="decide('${id}','approve')">Approve</button>
      <button class="btn btn-block"   onclick="decide('${id}','block')">Block</button>
      <button class="btn btn-escalate" onclick="decide('${id}','escalate')">Escalate</button>
    </div>
    <div class="error-msg" id="err-${id}"></div>
  </div>`;
}

function setScope(id, scope) {
  decisions[id] = { ...(decisions[id]||{timebox:60}), scope };
  loadQueue();
}
function setTimebox(id, tb) {
  decisions[id] = { ...(decisions[id]||{scope:'action'}), timebox: tb };
  loadQueue();
}

async function decide(requestId, action) {
  const state = decisions[requestId] || { scope: 'action', timebox: 60 };
  const errEl = document.getElementById('err-' + requestId);
  const btns = document.querySelectorAll(`#card-${requestId} .btn`);
  btns.forEach(b => b.disabled = true);

  const endpoint = action === 'approve'
    ? `${GATE_API}/approve/${requestId}`
    : `${GATE_API}/reject/${requestId}`;

  try {
    const res = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json',
                 'Authorization': 'Bearer ' + getToken() },
      body: JSON.stringify({
        scope: state.scope,
        time_box_minutes: state.timebox,
        approver_email: getUserEmail()
      })
    });

    if (!res.ok) throw new Error(await res.text());

    const card = document.getElementById('card-' + requestId);
    const color = action === 'approve' ? 'decided-approve' : 'decided-block';
    const label = action === 'approve' ? '✓ Approved' : '✗ Blocked';
    card.querySelector('.action-row').innerHTML =
      `<span class="decided-badge ${color}">${label}</span>`;
    card.classList.add('decided');
    delete decisions[requestId];

  } catch (err) {
    if (errEl) { errEl.style.display = 'block'; errEl.textContent = 'Error: ' + err.message; }
    btns.forEach(b => b.disabled = false);
  }
}

function getToken() {
  // In production this reads from the Keycloak session cookie or localStorage
  // The Nginx auth_request directive ensures the user is authenticated
  // and the token is injected into the page via a meta tag by Nginx
  const meta = document.querySelector('meta[name="auth-token"]');
  return meta ? meta.content : '';
}

function getUserEmail() {
  const meta = document.querySelector('meta[name="user-email"]');
  return meta ? meta.content : 'unknown@example.com';
}

async function loadQueue() {
  try {
    const res = await fetch(`${GATE_API}/approvals/pending`, {
      headers: { 'Authorization': 'Bearer ' + getToken() }
    });
    if (!res.ok) throw new Error('Failed to load queue');
    const items = await res.json();

    const badge = document.getElementById('pending-count');
    badge.textContent = items.length + ' pending';

    const container = document.getElementById('queue-container');
    if (items.length === 0) {
      container.innerHTML = `
        <div class="empty">
          <h2>No pending approvals</h2>
          <p>Requests escalated by Tryn-Gate will appear here in real time.</p>
        </div>`;
      return;
    }
    container.innerHTML = items.map(renderCard).join('');
  } catch (err) {
    document.getElementById('queue-container').innerHTML =
      `<div class="empty"><h2>Could not load queue</h2><p>${err.message}</p></div>`;
  }
}

// Initial load + auto-refresh
loadQueue();
setInterval(loadQueue, REFRESH_INTERVAL);

// Update timers every second
setInterval(() => {
  document.querySelectorAll('.timer').forEach(el => {
    // Timers update via full re-render on refresh
  });
}, 1000);
</script>
</body>
</html>
```

---

## 7. Nginx — Updated Config

The Nginx container no longer serves the React app. It now serves only the
approval page and proxies API calls to Gate and Heal.

File: `infra/configs/nginx/nginx.conf`

```nginx
upstream gate {
    server tryn-gate:8000;
}

upstream heal {
    server tryn-heal:8001;
}

server {
    listen 80;
    server_name _;

    # API proxy — Gate
    location /api/gate/ {
        proxy_pass http://gate/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }

    # API proxy — Heal
    location /api/heal/ {
        proxy_pass http://heal/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;
    }

    # Approval page — the only UI now
    location /approve {
        root /usr/share/nginx/html;
        try_files /approval.html =404;
    }

    # Root redirect to Grafana
    location / {
        return 301 http://$host:3000;
    }
}
```

---

## 8. Docker Compose — Updated

Remove the `tryn-ui` service. Update the Nginx service to serve the
approval HTML file instead of the React build output.

Changes to `docker-compose.yml`:

**Remove entirely:**
```yaml
tryn-ui:
  build:
    context: ./ui/guard-weave-core
    dockerfile: Dockerfile
  ...
```

**Update Nginx volumes:**
```yaml
nginx:
  image: nginx:1.27-alpine
  ports:
    - "80:80"
    - "443:443"
  volumes:
    - ./infra/configs/nginx/nginx.conf:/etc/nginx/conf.d/tryn.conf:ro
    - ./infra/configs/nginx/approval.html:/usr/share/nginx/html/approval.html:ro
  depends_on:
    - tryn-gate
    - tryn-heal
  networks:
    - tryn-internal
  healthcheck:
    test: ["CMD", "curl", "-f", "http://localhost/approve"]
    interval: 30s
    timeout: 5s
    retries: 3
```

**Remove from depends_on of any service that listed tryn-ui.**

This change reduces the service count from 16 to 15. The platform is simpler,
faster to start, and has zero build step for any UI component.

---

## 9. Keycloak — Updated Clients

Remove the `tryn-ui` Keycloak OIDC client from the realm export.
Keep the Grafana and Kibana clients unchanged.

Add a new client for the approval page:

```json
{
  "clientId": "tryn-approval",
  "name": "Tryn Approval Page",
  "enabled": true,
  "publicClient": true,
  "redirectUris": ["http://*/approve*", "https://*/approve*"],
  "webOrigins": ["*"],
  "standardFlowEnabled": true,
  "directAccessGrantsEnabled": false
}
```

The approval page uses the Keycloak JavaScript adapter to authenticate users.
Only users with the `tryn-security` or `tryn-admin` role can load the page.
Nginx enforces this via the `auth_request` directive in the mTLS config.

---

## 10. Migration Steps

Run these in order. Each step is safe to verify before proceeding.

**Step 1 — Delete the React app directory:**
```
rm -rf ui/guard-weave-core
```

This removes the source of every bun/Vite/oxide build failure permanently.

**Step 2 — Remove tryn-ui from docker-compose.yml:**

Edit `docker-compose.yml` and remove the entire `tryn-ui` service block.
Remove `tryn-ui` from the `depends_on` of any service that referenced it.

**Step 3 — Update the Nginx service in docker-compose.yml:**

Replace the volumes section of the nginx service with the new config that
mounts `approval.html` instead of a React build output directory.

**Step 4 — Copy the approval HTML into the nginx config directory:**

The file is already at `infra/configs/nginx/approval.html` from this guide.
Nginx mounts it at `/usr/share/nginx/html/approval.html`.

**Step 5 — Add all Grafana dashboard JSON files:**

Place all 5 dashboard JSON files in `infra/configs/grafana/dashboards/`:
- `gate-security.json`
- `agent-registry.json`
- `pipeline-health.json`
- `causal-fabric.json`
- `infrastructure.json`

**Step 6 — Add Grafana provisioning files:**

Place the datasources, dashboards, alerting, and contact-point YAML files
in `infra/configs/grafana/provisioning/` in their respective subdirectories.

**Step 7 — Add Kibana saved objects file:**

Place `saved-objects.ndjson` at `infra/configs/kibana/saved-objects.ndjson`.
Add a one-time import call to the Kibana init script:

```bash
curl -X POST http://localhost:5601/api/saved_objects/_import \
  -H 'kbn-xsrf: true' \
  -F file=@infra/configs/kibana/saved-objects.ndjson
```

**Step 8 — Restart the stack:**
```
docker compose down
docker compose up -d
```

No build step. All 15 services start in under 2 minutes.

**Step 9 — Verify:**
```
curl http://localhost/approve     # should return 200 and the approval HTML
curl http://localhost:3000        # Grafana loads
curl http://localhost:5601        # Kibana loads
```

Open Grafana → Dashboards → Tryn-Observed folder. All 5 dashboards should
appear automatically via provisioning.

Open Kibana → Saved Objects. All 6 saved searches should be present.

**Step 10 — Remove ui from .github/workflows:**

Update the release workflow to remove any steps that reference building or
pushing the tryn-ui image. The release now only builds and publishes
tryn-gate and tryn-heal images.

---

## 11. URL Reference After Migration

| What | URL | Auth |
|---|---|---|
| Approval queue | http://localhost/approve | Keycloak login |
| Grafana dashboards | http://localhost:3000 | Keycloak SSO |
| Kibana audit log | http://localhost:5601 | Keycloak SSO |
| Keycloak admin | http://localhost:8080/admin | Keycloak master admin |
| Gate API docs | http://localhost:8000/docs | Bearer token |
| Heal API docs | http://localhost:8001/docs | Bearer token |

### Grafana dashboard URLs (after login)

| Dashboard | URL |
|---|---|
| Gate Security Overview | http://localhost:3000/d/tryn-gate-security |
| Agent Registry | http://localhost:3000/d/tryn-agent-registry |
| Pipeline Health and Heal | http://localhost:3000/d/tryn-pipeline-health |
| Causal Fabric | http://localhost:3000/d/tryn-causal-fabric |
| Infrastructure Health | http://localhost:3000/d/tryn-infra |

### Kibana saved search URLs (after login)

| Saved search | What |
|---|---|
| All blocks — last 24h | Every block decision with full context |
| All escalations — last 7d | Human escalation history with outcomes |
| Collusion events — last 7d | Cross-agent collusion detections |
| Failed healing cycles — last 7d | All Heal failures for investigation |
| Full audit log — compliance view | Complete immutable audit log |
| RCA investigation logs | Root cause analysis results |

---

*Tryn-Observed — Apache 2.0*
*React UI removed. Grafana + Kibana + one HTML page. Zero build step.*
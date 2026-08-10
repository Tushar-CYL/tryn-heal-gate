# Tryn-Observed — Complete Fix Guide to 100% Prod-Ready

> **Purpose:** Step-by-step instructions to fix every remaining blocker and reach v1.0.0 launch
> **Total time:** 1 focused day (~8-9 hours)
> **Prerequisites:** Repo cloned, WSL2 running, internet access

---

## Overview — 7 Fixes in Order

| Fix | What | Time |
|---|---|---|
| Fix 1 | Vite version bug — UI cannot build | 30 min |
| Fix 2 | 2 failing heal unit tests | 1 hour |
| Fix 3 | Verify on clean machine | 2 hours |
| Fix 4 | mTLS end-to-end with real certs | 1 hour |
| Fix 5 | Release pipeline — push real images | 3 hours |
| Fix 6 | OTel load test with real numbers | 30 min |
| Fix 7 | Dev cert warning hardened | 30 min |

Do them in this exact order. Each fix depends on the previous one passing.

---

## Fix 1 — Vite Version Bug (30 minutes)

### What is broken

`ui/guard-weave-core/package.json` has `"vite": "^8.1.5"`. Vite does not have
a version 8. Latest stable is v6.x. This causes the Bun build to fail with:

```
SyntaxError: Export named 'parseEnv' not found in module 'util'
```

The tryn-ui Docker container cannot build. The 5-screen React control plane
is completely inaccessible until this is fixed.

### Steps to fix

**Step 1.1** — Open the file:
```
ui/guard-weave-core/package.json
```

Find the line:
```
"vite": "^8.1.5"
```

Change it to:
```
"vite": "^6.0.0"
```

**Step 1.2** — Also check for any other vite-related packages in the same file
that may reference v8. Common ones to check:

```
"@vitejs/plugin-react"     → should be "^4.0.0" or later
"vite-tsconfig-paths"      → should be compatible with vite 6
```

Update any that reference vite 8 to their vite 6 compatible versions.

**Step 1.3** — Test the build locally before rebuilding the Docker image:

Navigate into the UI directory and run:
```
cd ui/guard-weave-core
bun install
bun run build
```

Expected result: build completes with no errors and a `dist/` directory is
created. If it fails, read the error — it will tell you exactly which package
has a version conflict.

**Step 1.4** — Rebuild the Docker image:

From the repo root:
```
docker compose build tryn-ui
```

Expected result: build completes successfully with no errors.

**Step 1.5** — Start the UI container and confirm it serves:
```
docker compose up -d tryn-ui
curl -s -o /dev/null -w "%{http_code}" http://localhost:3100
```

Expected result: `200`

**Step 1.6** — Open a browser to `http://localhost:3100` and confirm the
React application loads and shows the Keycloak login redirect.

### Verification

Fix 1 is complete when:
- `bun run build` exits with code 0
- `docker compose build tryn-ui` exits with code 0
- `curl http://localhost:3100` returns 200
- The browser shows the Tryn UI login page

---

## Fix 2 — Two Failing Heal Unit Tests (1 hour)

### What is broken

Two tests in `tests/unit/heal/test_components_register.py` fail with:
```
psycopg2.OperationalError: could not translate host name "postgres" to address
```

The tests try to connect to a host named `postgres` — the Docker service name.
When the tests run on the host machine directly (not inside Docker), there is
no DNS entry for `postgres`. The hostname resolves only inside the Docker
Compose network.

The code is correct. The test configuration is wrong.

### Steps to fix

**Step 2.1** — Find where the database hostname is configured for tests.

Look for a `conftest.py` file in the tests directory. Check these locations:
```
tests/conftest.py
tests/unit/conftest.py
tests/unit/heal/conftest.py
```

Also check for environment variable loading in any of these files. Look for
`POSTGRES_HOST`, `DATABASE_URL`, or `DB_HOST` being set.

**Step 2.2** — Find where the connection string is built.

Open `tests/unit/heal/test_components_register.py` and look at the import
section. Find which service or fixture provides the database connection. Trace
it back to where the hostname is set.

Common patterns:
```python
# Pattern A — environment variable
host = os.getenv("POSTGRES_HOST", "postgres")

# Pattern B — hardcoded
conn = psycopg2.connect(host="postgres", ...)

# Pattern C — from settings object
settings.database_url = "postgresql://user:pass@postgres:5432/tryndb"
```

**Step 2.3** — Fix the default hostname.

Wherever the hostname defaults to `"postgres"`, change the default to
`"localhost"`:

```python
# Before
host = os.getenv("POSTGRES_HOST", "postgres")

# After
host = os.getenv("POSTGRES_HOST", "localhost")
```

If the connection string is hardcoded, change `postgres` to `localhost` in
the default value or extract it to an environment variable.

**Step 2.4** — Add a pytest.ini or conftest.py entry to set the environment
variable for test runs.

If `conftest.py` does not exist at `tests/conftest.py`, create it:

```python
import os
import pytest

def pytest_configure(config):
    """Set test environment defaults."""
    os.environ.setdefault("POSTGRES_HOST", "localhost")
    os.environ.setdefault("POSTGRES_PORT", "5432")
    os.environ.setdefault("REDIS_HOST", "localhost")
    os.environ.setdefault("QDRANT_HOST", "localhost")
    os.environ.setdefault("ELASTICSEARCH_HOST", "localhost")
```

This runs before any test and sets all service hostnames to localhost so tests
work both on the host machine and inside Docker.

**Step 2.5** — Make sure PostgreSQL is actually running before running the
tests. These are integration tests that need a real PostgreSQL connection:

```
docker compose up -d postgres
```

Wait 5 seconds then run just the failing tests:
```
pytest tests/unit/heal/test_components_register.py -v
```

Expected result: both tests pass.

**Step 2.6** — Run the full unit test suite to confirm nothing else broke:
```
pytest tests/unit/ -v --tb=short
```

Expected result: all 93 tests pass with the noted Redpanda-unreachable skips.

### Verification

Fix 2 is complete when:
- `pytest tests/unit/heal/test_components_register.py -v` shows 2 PASSED
- `pytest tests/unit/ -v` shows no FAILED results

---

## Fix 3 — Verify on a Clean Machine (2 hours)

### Why this matters

Everything so far has been verified on the development machine — the same
machine where the code was written. That machine has accumulated configuration,
installed packages, and environment state that a new user will not have.

A clean machine verification proves the install actually works for someone
encountering the project for the first time.

### Steps to fix

**Step 3.1** — Provision a clean machine.

Options in order of preference:
- A second physical machine with a fresh Ubuntu 22.04 LTS install
- A fresh Ubuntu 22.04 LTS VM using VirtualBox, VMware, or Hyper-V
- A cloud VM: AWS EC2 t3.large, GCP e2-standard-2, or Azure Standard_D2s_v3
  with Ubuntu 22.04 LTS — these cost a few dollars for a few hours

Minimum specs: 4 CPU cores, 8GB RAM, 40GB disk.

**Step 3.2** — On the clean machine, install only what a new user would have:

```
sudo apt update && sudo apt install -y git curl
```

Nothing else. No Python, no Docker, no pip — the installer must handle all of
these.

**Step 3.3** — Clone the repository:
```
git clone https://github.com/your-org/tryn-observed
cd tryn-observed
```

**Step 3.4** — Run the installer and time it:
```
time bash scripts/install.sh
```

Watch for any errors. Write down every error you see, exactly as it appears.

Common issues you may encounter on a clean machine:

Issue: `vm.max_map_count` too low for Elasticsearch
Fix: `sudo sysctl -w vm.max_map_count=262144`
Then add to `/etc/sysctl.conf`: `vm.max_map_count=262144`

Issue: Docker not found
Fix: The installer should handle this. If it does not, run:
`curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker $USER`
Then log out and back in.

Issue: Port already in use
Fix: Check what is using the port with `sudo lsof -i :PORT` and stop it.

Issue: Python 3.12 not available
Fix: `sudo add-apt-repository ppa:deadsnakes/ppa && sudo apt install python3.12`

**Step 3.5** — Run the configuration wizard:
```
tryn start
```

Answer the wizard prompts with test values:
- Admin email: test@example.com
- LLM mode: Online
- Provider: Groq (or whatever you have an API key for)
- API key: your real key
- Model: llama-3.3-70b-versatile
- Slack: skip (press n)

**Step 3.6** — Wait for all services to start. The startup summary should
print all 16 service URLs and credentials.

**Step 3.7** — Run the verification suite:
```
bash scripts/verify-all-phases.sh
```

Expected result: all phase verifiers pass. Record the exact output.

**Step 3.8** — Open a browser to the printed UI URL and confirm:
- Tryn UI loads at the printed address
- Grafana loads at its printed address
- Kibana loads at its printed address
- The Keycloak login page appears when accessing the Tryn UI

**Step 3.9** — Run the E2E tests:
```
pytest tests/e2e/ -v --timeout=120
```

Expected result: all E2E tests pass.

**Step 3.10** — Run the CLI bash test:
```
bash tests/e2e/test_cli_e2e.sh
```

Expected result: all CLI commands tested and pass.

### Fixing issues found on the clean machine

If anything fails on the clean machine, fix it in the installer script and
documentation before proceeding. Do not proceed to Fix 4 until the clean
machine verification is 100% green.

Every issue you hit on the clean machine is an issue a new user will hit.
Fix it now so they never see it.

### Verification

Fix 3 is complete when:
- A person with no prior knowledge of the project can reach a running platform
  in under 10 minutes following only the README instructions
- `bash scripts/verify-all-phases.sh` returns exit code 0 on the clean machine
- All E2E tests pass on the clean machine

---

## Fix 4 — mTLS End-to-End with Real Certs (1 hour)

### What is broken

The mTLS code is written and correct but has never been run with real
certificates. Three things prevent it from being active:

- `TRYN_REQUIRE_MTLS=false` by default — mTLS is in soft mode
- The active Nginx config is `nginx.conf` (HTTP port 80), not `nginx.mtls.conf`
- No `docker-compose.mtls.yml` override exists to switch to the mTLS config
- No one has walked through the full flow: generate cert → register agent →
  receive cert → call Gate with cert → request succeeds

### Steps to fix

**Step 4.1** — Generate real certificates using the existing script.

Run from the repo root:
```
bash scripts/generate-certs.sh --self-signed tryn.local
```

This generates:
- A CA certificate at `infra/configs/nginx/certs/ca.crt`
- A server certificate for the domain at `infra/configs/nginx/certs/server.crt`
- A server key at `infra/configs/nginx/certs/server.key`

Confirm the files exist:
```
ls -la infra/configs/nginx/certs/
```

**Step 4.2** — Create `docker-compose.mtls.yml` override file.

Create the file at the repo root:

The file must do three things:
- Override the Nginx service to use `nginx.mtls.conf` instead of `nginx.conf`
- Mount the generated certs into the Nginx container
- Set `TRYN_REQUIRE_MTLS=true` in the Gate environment

The Nginx service section mounts:
- `./infra/configs/nginx/nginx.mtls.conf` to `/etc/nginx/conf.d/tryn.conf`
- `./infra/configs/nginx/certs/` to `/etc/nginx/certs/`

The Gate service section adds:
- Environment variable `TRYN_REQUIRE_MTLS=true`

**Step 4.3** — Start the stack with mTLS overlay:
```
docker compose -f docker-compose.yml -f docker-compose.mtls.yml up -d
```

Wait for all services to be healthy:
```
docker compose ps
```

**Step 4.4** — Register a test agent and receive a certificate.

Make a POST request to the agent registration endpoint. Because mTLS is not
yet required for the registration endpoint itself (only for the request
endpoint), this can be done with a plain HTTPS call:

```
curl -k -X POST https://localhost:443/api/gate/agents/register \
  -H "Authorization: Bearer $(tryn get-admin-token)" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "mtls-test-agent",
    "purpose_text": "Test agent for mTLS verification",
    "allowed_resources": ["test"],
    "owner_email": "test@example.com"
  }'
```

The response should include three new fields: `certificate`, `private_key`,
and `ca_certificate` in PEM format.

**Step 4.5** — Save the certificate and key from the response.

Save `certificate` to `/tmp/agent.crt`
Save `private_key` to `/tmp/agent.key`
Save `ca_certificate` to `/tmp/ca.crt`

**Step 4.6** — Make a request to Gate using the client certificate:

```
curl -k \
  --cert /tmp/agent.crt \
  --key /tmp/agent.key \
  --cacert /tmp/ca.crt \
  -X POST https://localhost:443/api/gate/request \
  -H "Content-Type: application/json" \
  -d '{
    "resource": "test",
    "action": "read",
    "request_text": "read test resource for verification"
  }'
```

Expected result: a JSON response with `"decision": "approve"` or
`"decision": "block"` — either is correct. The key is that it does not return
a 403 with a certificate error.

**Step 4.7** — Confirm mTLS rejects requests without a certificate:

```
curl -k \
  -X POST https://localhost:443/api/gate/request \
  -H "Content-Type: application/json" \
  -d '{
    "resource": "test",
    "action": "read",
    "request_text": "test"
  }'
```

Expected result: `400` or `403` with an error about missing client certificate.
If this returns a decision, mTLS is not being enforced — check the Nginx
config and the TRYN_REQUIRE_MTLS environment variable.

**Step 4.8** — Update `docker-compose.yml` to make mTLS the default.

Once mTLS is confirmed working, change the default value of `TRYN_REQUIRE_MTLS`
in `docker-compose.yml` from `false` to `true`. Add a note in the compose file
that the user must run `generate-certs.sh` before starting in production mode.

Update `tryn start` in the CLI to detect whether certs are present and run
`generate-certs.sh --self-signed localhost` automatically on first run if
no certs are found.

### Verification

Fix 4 is complete when:
- A cert-authenticated request to Gate returns a decision (not a cert error)
- A request without a cert returns 403 (not a decision)
- The behavior matches whether `TRYN_REQUIRE_MTLS` is true or false
- The flow is documented in `docs/connect-agent.md` with the exact curl commands

---

## Fix 5 — Release Pipeline — Push Real Images (3 hours)

### What is broken

`.github/workflows/release.yml` is written but has never been triggered.
No Docker Hub organization exists. No GitHub repository secrets are set.
No public images exist. No cosign verify has been run against a real image.

### Steps to fix

**Step 5.1** — Create Docker Hub account and organization.

Go to hub.docker.com and create an account if you do not have one. Create
an organization named `tryn-observed` or use your personal namespace. Create
three repositories inside it:
- `tryn-gate` — set to public
- `tryn-heal` — set to public
- `tryn-ui` — set to public

**Step 5.2** — Create Docker Hub access token.

In Docker Hub, go to Account Settings → Security → New Access Token.
Name it `github-actions`. Set permission to Read, Write, Delete.
Copy the token — you will only see it once.

**Step 5.3** — Add secrets to the GitHub repository.

Go to your GitHub repository → Settings → Secrets and variables → Actions →
New repository secret.

Add these secrets:
- `DOCKERHUB_USERNAME` — your Docker Hub username
- `DOCKERHUB_TOKEN` — the access token from Step 5.2

**Step 5.4** — Review the release workflow file.

Open `.github/workflows/release.yml` and verify these sections are correct:

The `jobs.test` section should run:
- `pytest tests/unit/ -v`
- `pip-audit --requirement agents/gate/requirements.txt`
- `pip-audit --requirement agents/heal/requirements.txt`
- `trivy image` on the built images
- `helm lint helm/`

The `jobs.build` section should use:
- `docker/setup-buildx-action`
- `docker/login-action` with `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` secrets
- `docker/build-push-action` with `platforms: linux/amd64,linux/arm64`
- Tags: `tryn-observed/tryn-gate:${{ github.ref_name }}` and
  `tryn-observed/tryn-gate:latest`

The `jobs.sign` section should use:
- `sigstore/cosign-installer`
- `cosign sign` with `--yes` flag for keyless signing

The `jobs.sbom` section should use:
- `anchore/syft-action`
- Output attached to GitHub release as `tryn-gate-sbom.spdx`

**Step 5.5** — Push a release candidate tag to trigger the pipeline.

Make sure you are on the main branch with all fixes from Fix 1-4 committed:
```
git add -A
git commit -m "fix: all 10 roadmap gaps + fix vite version + fix heal tests + mtls"
git push origin main
```

Then tag the release candidate:
```
git tag v1.0.0-rc1
git push origin v1.0.0-rc1
```

**Step 5.6** — Watch the GitHub Actions pipeline run.

Go to the GitHub repository → Actions tab. You should see the release workflow
running. Click on it and watch each job.

Common failure points and how to fix them:

Failure: `docker login failed`
Fix: Check DOCKERHUB_USERNAME and DOCKERHUB_TOKEN secrets are set correctly.
Regenerate the Docker Hub token if needed.

Failure: `buildx: no such builder`
Fix: Add `docker/setup-buildx-action@v3` to the workflow before the build step.

Failure: `cosign: OIDC token fetch failed`
Fix: Add `id-token: write` permission to the workflow's permissions block.

Failure: `trivy: image not found`
Fix: The trivy scan must run after the image is built but before it is pushed.
Pull the locally built image first: `docker pull tryn-gate:${{ github.sha }}`.

Failure: `helm lint failed`
Fix: Open the Helm chart and fix the specific template error reported.

**Step 5.7** — After the pipeline succeeds, verify the images are on Docker Hub:

```
docker pull tryn-observed/tryn-gate:1.0.0-rc1
```

Expected result: image downloads successfully.

**Step 5.8** — Verify the Cosign signature:

Install cosign locally if not already installed:
```
curl -O -L https://github.com/sigstore/cosign/releases/latest/download/cosign-linux-amd64
chmod +x cosign-linux-amd64
sudo mv cosign-linux-amd64 /usr/local/bin/cosign
```

Then verify:
```
cosign verify \
  --certificate-identity-regexp "https://github.com/your-org/tryn-observed/" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  tryn-observed/tryn-gate:1.0.0-rc1
```

Expected result: verification output showing the certificate details and a
success message. This proves the image was built by the GitHub Actions
workflow and not tampered with after.

**Step 5.9** — Test that a new user can pull and verify the image:

On the clean machine from Fix 3, run:
```
docker pull tryn-observed/tryn-gate:1.0.0-rc1
cosign verify \
  --certificate-identity-regexp "https://github.com/your-org/tryn-observed/" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  tryn-observed/tryn-gate:1.0.0-rc1
```

Both commands must succeed.

**Step 5.10** — Update docker-compose.yml to use the published image instead
of building locally.

Change the Gate service:
```yaml
# Before
build:
  context: ./agents/gate
  dockerfile: Dockerfile

# After
image: tryn-observed/tryn-gate:1.0.0-rc1
```

Do the same for tryn-heal and tryn-ui.

This means `tryn install` now pulls images from the registry (fast, verified)
instead of building locally (slow, unverified).

### Verification

Fix 5 is complete when:
- GitHub Actions release workflow runs with 0 failed jobs
- `docker pull tryn-observed/tryn-gate:1.0.0-rc1` succeeds from any machine
- `cosign verify` succeeds on the pulled image
- The GitHub release page shows the SBOM as a downloadable attachment

---

## Fix 6 — OTel Load Test with Real Numbers (30 minutes)

### What is broken

The OTel load test script and sampling configuration exist but the test has
never been run. The sampling percentages (10% for approves, 100% for blocks)
are educated guesses. Real production behavior at high request volume is
unknown.

### Steps to fix

**Step 6.1** — Install the load testing tool on the dev machine:

```
sudo apt install -y apache2-utils
```

This provides `ab` (Apache Bench). Alternatively install `hey`:
```
curl -sSf https://gobinary.io/hey | sh
```

**Step 6.2** — Make sure the full stack is running:
```
docker compose ps
```

All 16 services must be healthy before the load test.

**Step 6.3** — Open Grafana in the browser at `http://localhost:3000`.

Navigate to the infrastructure dashboard. Keep the following panels visible
during the test:
- OTel Collector queue depth
- Elasticsearch indexing rate (documents per second)
- Gate request latency p95
- Gate request throughput (requests per second)

**Step 6.4** — Run the load test script:
```
bash scripts/load-test-otel.sh
```

If the script accepts parameters, run it with 1000 rps for 60 seconds as
specified in the roadmap. If the script uses `ab`:

```
ab -n 60000 -c 100 \
  -H "Content-Type: application/json" \
  -p /tmp/test-request.json \
  http://localhost:8000/gate/request
```

Where `/tmp/test-request.json` contains a valid gate request payload using
a pre-registered test agent.

**Step 6.5** — Observe and record during the 60-second burst:

Record these values at 10-second intervals:
- Gate p95 latency (milliseconds)
- OTel Collector queue depth (number of items)
- Elasticsearch indexing rate (documents/second)
- Any error rate in Gate responses

**Step 6.6** — Evaluate the results:

Acceptable results:
- Gate p95 latency stays below 500ms during the burst
- OTel Collector queue does not grow unboundedly (should stabilize)
- Elasticsearch indexing rate keeps up with the OTel export rate
- Gate error rate stays below 1%

If Gate latency spikes above 500ms: the OTel instrumentation is adding too
much overhead. Reduce the sampling rate for low-risk approves to 5% or 1%.

If the OTel Collector queue grows unboundedly: add a memory_limiter processor
to the OTel Collector config with a limit of 256MB.

If Elasticsearch falls behind: reduce the batch size in the OTel Collector
Elasticsearch exporter from the default to 50 documents per batch.

**Step 6.7** — Update the OTel Collector config with measured sampling rates.

Open `infra/configs/otelcol/otelcol.yml`. Find the `tail_sampling` processor.
Update the sampling percentages based on actual measurements, not guesses.

**Step 6.8** — Document the load test results.

Add a section to `docs/api-reference.md` under "Observability at scale" with:
- The hardware spec of the test machine
- The requests per second tested
- The measured Gate p95 latency during burst
- The configured sampling percentages and the reasoning behind them
- The recommended minimum hardware for the stated request volume

### Verification

Fix 6 is complete when:
- The load test has been run and results recorded
- Sampling config reflects measured values, not guesses
- Results are documented in api-reference.md

---

## Fix 7 — Dev Cert Warning Hardened (30 minutes)

### What is broken

The dev placeholder TLS certificates in `infra/configs/elasticsearch/certs/`
are still in place. The verifier warns about this but does not clearly guide
the user to fix it. A user who deploys without replacing certs will have
insecure TLS and may not realize it.

### Steps to fix

**Step 7.1** — Confirm the existing warning in `tryn start`.

Open `cli/commands/start.py` and find the dev cert detection code. Confirm
the warning message is printed prominently — not buried in a log file, not
printed in the same color as normal output.

The warning must:
- Be printed in yellow or red text using Rich
- Include the exact command the user must run to fix it
- Be printed before the service startup begins, not after

If the warning is not prominent enough, update it to look like:

```
⚠️  WARNING: Development TLS certificates detected
   These certificates are NOT safe for production use.
   Run this command before exposing to a network:
   bash scripts/generate-certs.sh --self-signed yourdomain.com
   Then restart with: tryn restart
```

**Step 7.2** — Make the warning unblockable for network-exposed deployments.

Add a check in `tryn start`: if the machine has a non-loopback network
interface (meaning services are reachable from outside localhost) AND
dev certs are still in place, refuse to start with a clear error message
and instructions to generate real certs first.

This prevents the most dangerous case: someone accidentally exposing dev
certs to a corporate network or the internet.

**Step 7.3** — Update the quickstart documentation.

Open `docs/quickstart.md`. Add a section at the very top after the
three-command quickstart:

```markdown
## Before exposing to a network

The default install uses development TLS certificates.
Before any machine other than localhost can reach this platform:

1. Generate certificates:
   bash scripts/generate-certs.sh --self-signed yourdomain.com

2. Restart the platform:
   tryn restart

For production deployments with real domains, use:
   bash scripts/generate-certs.sh --letsencrypt yourdomain.com
```

**Step 7.4** — Add cert generation to the `tryn start` first-run wizard.

In the first-run configuration wizard, add a step that asks:
```
Will this platform be accessible from other machines? [y/n]
```

If yes: automatically run `generate-certs.sh --self-signed localhost` before
starting services. Tell the user what was done and how to replace the certs
with real ones later.

If no: proceed with dev certs and show the warning.

### Verification

Fix 7 is complete when:
- `tryn start` shows a prominent colored warning when dev certs are detected
- Starting with dev certs on a network-exposed machine shows an error and stops
- `docs/quickstart.md` has the cert replacement step before network exposure
- `scripts/generate-certs.sh --help` produces clear usage instructions

---

## Final Steps — Tag v1.0.0

After all 7 fixes are complete and verified, do these final steps.

### Final Step 1 — Run the complete Definition of Done checklist

Go through every item in Section 12 of `docs/tryn-observed-status-roadmap.md`.
Every item must be checked. Do not skip items. If anything is not checked,
fix it before proceeding.

### Final Step 2 — Run verify-all-phases.sh one more time on the clean machine

```
bash scripts/verify-all-phases.sh
```

Expected result: all phases pass, zero failures, zero warnings.

Also run the full E2E suite:
```
pytest tests/e2e/ -v --timeout=120
bash tests/e2e/test_cli_e2e.sh
```

Both must pass completely.

### Final Step 3 — Commit all changes

```
git add -A
git commit -m "release: v1.0.0 — all gaps closed, all blockers fixed, prod-ready"
git push origin main
```

### Final Step 4 — Tag v1.0.0

```
git tag -a v1.0.0 -m "Tryn-Observed v1.0.0 — Production Release

Two autonomous AI agents for AI agent security and pipeline self-healing.

Tryn-Gate: intercepts, analyzes, and governs every AI agent access request
Tryn-Heal: detects, diagnoses, and surgically heals pipeline failures

Features:
- Semantic intent fingerprinting (BAAI/bge-m3 + ONNX Runtime)
- Behavioral drift detection per agent
- Cross-agent collusion detection
- Live causal dependency graph (NetworkX)
- Pre-fix blast radius simulation
- Causal fix memory (Qdrant)
- Surgical component isolation with Redis queue buffer
- Cross-agent causal fabric (Redpanda, 6 topics)
- Full mTLS via Vault PKI
- Auto-suspend on collusion
- Audit log HMAC tamper detection
- Online and offline (air-gapped) modes
- 5-screen React UI with real-time WebSocket updates
- 12-command CLI from install to restore

Apache 2.0"

git push origin v1.0.0
```

### Final Step 5 — Watch the release pipeline

The `v1.0.0` tag push triggers `.github/workflows/release.yml`.

Go to GitHub Actions and watch all jobs pass:
- test: 93 unit tests pass, pip-audit clean, trivy clean, helm lint clean
- build: amd64 + arm64 images built and pushed to Docker Hub and GHCR
- sign: cosign signatures attached to all images
- sbom: SBOM files generated and attached to release
- release: GitHub release created with changelog, SBOM files, image links

When all jobs pass, the GitHub release page is live.

### Final Step 6 — Verify as a new user

On the clean machine from Fix 3, follow only the README instructions from
scratch. The README quickstart must work without any prior knowledge:

```
git clone https://github.com/your-org/tryn-observed
cd tryn-observed
tryn install
tryn start
```

Confirm:
- Under 10 minutes from clone to all services healthy
- All UI URLs accessible in browser
- A test agent can be registered and makes decisions
- cosign verify succeeds on the pulled images

If anything does not work, fix it before announcing the release.

### Final Step 7 — Announce

Once the clean machine test passes, the project is genuinely production-ready.

Announce in:
- GitHub Discussions: create a v1.0.0 announcement post
- Hacker News: Show HN post with the one-line product pitch
- relevant AI safety and MLOps communities
- LinkedIn if appropriate
- Product Hunt if you want wider visibility

---

## Complete Verification Checklist — v1.0.0

Run through this checklist. Every item must be checked before tagging.

### Code and tests
- [ ] `bun run build` succeeds in `ui/guard-weave-core/` with no errors
- [ ] `docker compose build tryn-ui` succeeds
- [ ] `pytest tests/unit/ -v` shows 0 FAILED (Redpanda skips acceptable)
- [ ] `pytest tests/e2e/ -v --timeout=120` shows 0 FAILED on clean machine
- [ ] `bash tests/e2e/test_cli_e2e.sh` passes on clean machine
- [ ] `bash scripts/verify-all-phases.sh` exits 0 on clean machine

### Security
- [ ] mTLS: request with valid cert → decision returned
- [ ] mTLS: request without cert → 403 returned
- [ ] Auto-suspend: collusion trigger → agents suspended in PostgreSQL < 10 seconds
- [ ] Vault rotation: `rotate-vault-secrets.sh` runs, services recover
- [ ] HMAC: `verify-audit-log.sh` exits 0 on clean data
- [ ] HMAC: `verify-audit-log.sh` exits 1 on tampered row (test by modifying one row)

### Operations
- [ ] `tryn backup` creates archive with all 5 components present and non-zero size
- [ ] `tryn restore` from that archive — all services recover with data intact
- [ ] `verify-audit-log.sh` runs post-restore and exits 0
- [ ] Grafana alert rules are provisioned — test alert fires correctly
- [ ] `docs/incident-response.md` has cluster-loss section with 7 steps
- [ ] Cluster-loss runbook tested: clean machine provision → tryn restore → all healthy

### Distribution
- [ ] GitHub Actions release pipeline ran on `v1.0.0-rc1` with 0 failed jobs
- [ ] `docker pull tryn-observed/tryn-gate:1.0.0` succeeds from clean machine
- [ ] `cosign verify` succeeds on the pulled image
- [ ] `helm lint helm/` passes
- [ ] Helm smoke test passes in kind
- [ ] SBOM file attached to GitHub release
- [ ] Clean machine install: under 10 minutes, all services healthy, no manual steps

### Documentation
- [ ] `docs/quickstart.md` has cert replacement step before network exposure
- [ ] `docs/connect-agent.md` has mTLS cert flow with exact curl commands
- [ ] `docs/security.md` references `scripts/verify-audit-log.sh` and it exists
- [ ] `docs/incident-response.md` cluster-loss section is complete
- [ ] `docs/api-reference.md` has OTel load test results and sampling config
- [ ] README.md three-command quickstart works exactly as written

### When all boxes are checked: tag v1.0.0 and ship it.

---

## What Comes After v1.0.0

These are not blockers for launch but are the roadmap for v1.1.0.

**Week 3-4 after launch:**
- Universal installer OS detection and auto-fix for all common failure modes
- macOS Apple Silicon (ARM64) end-to-end testing
- Grafana pre-built alert rules shipped in the repo and provisioned automatically
- Tryn UI real-time pipeline graph updates via WebSocket

**Month 2:**
- Native systemd deployment (no Docker) via `tryn install --native`
- Kubernetes/Helm cloud deployment via `tryn cloud init` and `tryn cloud install`
- Cloud IAM integration (AWS IAM role, GCP service account, Azure managed identity)
- Cloud event bus publishing (EventBridge, Pub/Sub, Event Grid) for SIEM integration

**Month 3:**
- Shadow agent discovery (detect unregistered agents making LLM API calls)
- MCP server scanning (find exposed MCP servers without authentication)
- Multi-region active-passive deployment
- Tryn Cloud (managed hosted version)

---

*Tryn-Observed — Apache 2.0*
*Once v1.0.0 is tagged: the code is done, the project is done, and it is genuinely production-ready.*

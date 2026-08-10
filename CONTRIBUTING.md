# Contributing to Tryn-Observed

Thank you for your interest in Tryn-Observed. This document explains how to
report bugs, propose changes, and submit pull requests.

---

## Code of conduct

This project follows the [Contributor Covenant](./CODE_OF_CONDUCT.md). By
participating, you agree to its terms.

---

## Ground rules

1. **One change per PR.** A pull request that bundles a refactor, a bug fix,
   and a new feature is impossible to review and impossible to revert.
2. **Keep the test suite green.** `bash scripts/verify-all-phases.sh` must
   pass before you open a PR. The CI workflow runs the same suite.
3. **Don't break the import contract.** `agents/gate/` and `agents/heal/`
   use bare-name imports inside their own package (e.g. `from config import
   SETTINGS`, not `from agents.gate.config`). Cross-agent references go
   through the `agents.gate.*` / `agents.heal.*` absolute prefix. The
   `tests/unit/conftest.py` sys.path swap and the `agents/__init__.py`
   shim exist precisely to keep both styles working — please preserve
   both.
4. **Update the docs.** Every behavior change goes in `docs/` (user
   journey) or `docs/security.md` / `docs/incident-response.md` /
   `docs/secrets-rotation.md` (operations). The master spec at
   `tryn-observed-master-doc.md` describes the intended system, not the
   as-built reality, so do not edit it unless the spec itself changes.

---

## Reporting bugs

Use the GitHub issue tracker. Please include:

- A short title
- The exact command(s) you ran
- The output you expected
- The output you got (full text, screenshots of terminal output are fine)
- Docker version (`docker version`), host OS, and (on Windows) WSL2 distro

If the bug only reproduces against a live stack, attach the output of
`bash scripts/verify-all-phases.sh`.

---

## Proposing changes

1. **Open an issue first** describing the problem and your proposed approach.
   Large changes need an issue before the PR.
2. **Wait for an ack.** Maintainers will confirm scope and assign a phase
   (Phase 9+ work has its own roadmap).
3. **Fork + branch.** Branch from `main`.
4. **Make the change.** Follow the project structure:
   - `agents/{gate,heal}/` — agent source
   - `infra/` — compose + configs + migrations
   - `scripts/` — bootstrap, init, verify, security scan
   - `tests/{unit,integration,e2e,ui,quality}/` — tests
   - `docs/` — user + operator docs
   - `ui/guard-weave-core/` — React control plane
   - `helm/` — Kubernetes chart
   - `cli/` — Typer CLI (`tryn` command)
5. **Run verifiers locally:**
   ```bash
   bash scripts/verify-all-phases.sh
   bash scripts/security-scan.sh
   ```
6. **Open the PR.** Reference the issue. Include a "How to verify" section
   that pastes the output of `verify-all-phases.sh` and any manual
   commands you ran.

---

## Development setup

### Prerequisites
- Docker 26.x + Docker Compose 2.27.x
- Python 3.12
- (Optional) Bun 1.x for the React UI
- (Optional) Helm 3.x if you change `helm/`

### Bring the stack up

```bash
cp .env.example .env
bash scripts/verify-phase1.sh        # bring up + init + unit tests
docker compose -f infra/docker-compose.yml up -d
```

### Run a single test file

```bash
pytest tests/unit/gate/test_approve_flow.py -v
pytest tests/unit/fabric/             # the whole suite
```

### Tear it down

```bash
docker compose -f infra/docker-compose.yml down        # keep volumes
docker compose -f infra/docker-compose.yml down -v     # full reset
```

---

## Coding conventions

- **Python.** Black formatting, 100-char lines, 4-space indent, type hints
  on public functions. Imports order: stdlib, third-party, local (with
  a blank line between groups).
- **Bash.** `set -euo pipefail`. Use the existing color helpers
  (`ok`, `warn`, `fail`, `hdr`) so output matches other scripts.
- **YAML.** 2-space indent. Reference `$VAR` env values via
  `${VAR:-default}`.
- **TypeScript.** ESLint config in `ui/guard-weave-core/eslint.config.js`
  is authoritative.

---

## Releasing

Releases are tagged `v0.X.Y`. Each tag triggers:

1. `docker compose -f infra/docker-compose.yml build`
2. Image push to the registry named in `infra/docker-compose.yml`
3. Helm chart tarball attach
4. GitHub release with changelog

Maintainers cut releases. Do not push tags without coordination.

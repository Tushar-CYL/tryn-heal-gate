# Tryn-Observed — Helm chart

Kubernetes deployment for the Tryn-Observed platform (Tryn-Gate +
Tryn-Heal + the supporting data plane). Mirrors the docker-compose
stack in `../infra/` but is parameterized for production tuning.

## Quickstart

```bash
# 1. Create the secrets the chart references (litellm key, db password,
#    elasticsearch password, optional slack webhook URL).
kubectl create namespace tryn-observed
kubectl create secret generic tryn-secrets \
  --from-literal=llm-api-key=sk-... \
  --from-literal=postgres-admin-password=... \
  --from-literal=postgres-password=... \
  --from-literal=elasticsearch-password=... \
  --from-literal=slack-webhook-url=https://hooks.slack.com/... \
  -n tryn-observed

# 2. Install the chart
helm install tryn-observed ./helm \
  --namespace tryn-observed \
  --set llm.provider=groq \
  --set llm.model=llama-3.3-70b-versatile \
  --set notifications.slack.enabled=true

# 3. Verify
kubectl get pods -n tryn-observed
```

## Values

See `values.yaml`. The most commonly overridden knobs:

| Key                       | Purpose                                            |
|---------------------------|----------------------------------------------------|
| `imageRegistry`           | Where images are pulled from (e.g. your private registry) |
| `gate.replicaCount`       | Number of Gate replicas                            |
| `heal.replicaCount`       | Number of Heal replicas                            |
| `llm.provider`            | `groq`, `openai`, `ollama`, etc.                   |
| `llm.mode`                | `online` (external API) or `offline` (Ollama)     |
| `ingress.enabled`         | Expose the UI behind a cluster Ingress              |
| `postgresql.enabled`      | Toggle the bundled Postgres (off if you bring your own) |

## Production notes

- **TLS**: every service that takes external traffic (Elasticsearch,
  Kibana, Grafana, Keycloak) must use cert-manager to issue production
  certs. The dev certs in the docker-compose tree are self-signed.
- **Secrets**: do not commit real secrets to git. Use `kubectl create
  secret` or an external secret operator.
- **mTLS between agents and Gate**: this chart does not yet wire the
  Phase 9 mTLS plan documented in `docs/security.md`. For now, Gate is
  reachable from inside the cluster without a client cert.

## Air-gapped install

```bash
# On internet-connected machine
bash scripts/export-images.sh
bash scripts/export-helm.sh            # produces dist/tryn-observed-X.Y.Z.tgz

# On air-gapped machine
bash scripts/load-images.sh tryn-images-X.Y.Z.tar.gz
helm install tryn-observed ./tryn-observed-X.Y.Z.tgz \
  --set llm.mode=offline \
  --set llm.offline.ollamaUrl=http://ollama:11434 \
  -n tryn-observed
```
# Offline / air-gapped deployment

The default Tryn-Observed stack uses Groq (or another hosted LLM
provider) via LiteLLM. In an air-gapped environment — defence,
healthcare, manufacturing, on-prem enterprise — the platform must
work with zero outbound internet access.

This doc shows how to run the platform with a local Ollama runtime
and a self-contained image set, then export everything to a tarball
for transfer to a fully disconnected machine.

---

## 1. Mode overview

The platform has two operating modes:

| mode       | LLM provider                              | internet required |
|------------|-------------------------------------------|-------------------|
| `online`   | Groq / OpenAI / Anthropic via LiteLLM     | yes               |
| `offline`  | local Ollama (e.g. llama3.2:3b)           | no                |

Switching modes only changes (a) which LiteLLM routing config is
mounted and (b) which LLM_PROVIDER env var the agents see. Every
other service is identical.

---

## 2. Online mode (default)

Bring up the stack as usual:

```bash
cp .env.example .env
bash scripts/install.sh
```

The default `.env` sets:

```
GROQ_API_KEY=...              # from your account
LITELLM_PROVIDER=groq
```

`infra/configs/litellm/config.yaml` (Groq) is loaded by the LiteLLM
container; the agents see `provider=groq` in `/gate/health` and
`/heal/health`.

---

## 3. Offline mode (local Ollama)

### 3.1 Add the offline override

The offline override layers `infra/docker-compose.offline.yml` on top
of the main compose file. It (a) adds the `tryn-ollama` service, (b)
swaps in `config.offline.yaml` for LiteLLM, and (c) sets
`LITELLM_PROVIDER=ollama`.

Bring the stack up with the override:

```bash
docker compose -f infra/docker-compose.yml \
               -f infra/docker-compose.offline.yml up -d
```

Or, with the CLI:

```bash
tryn start --offline
```

### 3.2 Pull the model

On an internet-connected machine, pull the model into the Ollama
container:

```bash
docker exec -it tryn-ollama ollama pull llama3.2:3b
```

For larger models use `llama3.1:8b` or `qwen2.5:14b` — anything
Ollama serves works. The trade-off is inference speed vs. quality of
LiteLLM's RCA reasoning.

### 3.3 Verify

```bash
curl -X POST http://localhost:11434/api/generate \
  -d '{"model": "llama3.2:3b", "prompt": "test"}'
```

The agents will now route their LiteLLM calls through Ollama. You
can confirm in `/gate/health`:

```json
{
  "status": "ok",
  "checks": {
    "litellm": {"status": true, "provider": "ollama"}
  }
}
```

### 3.4 Embedding model is local

The BAAI/bge-m3 ONNX model is bundled into both Gate and Heal images
at `/app/models/hf-bge-m3`. The Dockerfile downloads it at build
time; if the build host has no internet, the download is skipped and
the hash encoder fallback is used (lower quality but functional).

For air-gapped builds, see [§4](#4-air-gapped-build-and-export)
below — pre-pull the model and bundle it into the image.

---

## 4. Air-gapped build and export

For a fully disconnected target machine.

### 4.1 On the internet-connected machine

#### Pull all images

```bash
bash scripts/export-images.sh
# Produces: ./tryn-images-<timestamp>.tar.gz
```

The script captures every service image in `infra/docker-compose.yml`
plus the Ollama model. The resulting tarball is typically 4-8 GB.

#### Package the Helm chart

```bash
bash scripts/export-helm.sh
# Produces: ./dist/tryn-observed-0.9.0.tgz
```

#### Pull the Ollama model

The Ollama model isn't in the image tarball — export it separately:

```bash
docker exec tryn-ollama ollama cp llama3.2:3b /models/llama3.2-3b.tar
docker cp tryn-ollama:/models/llama3.2-3b.tar ./ollama-llama3.2-3b.tar
```

#### Transfer everything

```bash
scp tryn-images-<timestamp>.tar.gz ollama-llama3.2-3b.tar \
    dist/tryn-observed-0.9.0.tgz user@airgapped-host:~/
```

### 4.2 On the air-gapped machine

#### Load images

```bash
bash scripts/load-images.sh tryn-images-<timestamp>.tar.gz
docker load < ollama-llama3.2-3b.tar
```

#### Bring the stack up

```bash
docker compose -f infra/docker-compose.yml \
               -f infra/docker-compose.offline.yml up -d
```

#### Verify

```bash
docker compose ps     # all 16 services Up
curl http://localhost:8000/gate/health   # litellm.provider=ollama
curl http://localhost:8001/heal/health   # litellm.provider=ollama
```

#### Block outbound traffic to prove it

```bash
# Linux
sudo iptables -A OUTPUT -p tcp --dport 443 -j DROP

# Windows (PowerShell, admin)
New-NetFirewallRule -DisplayName "Block outbound 443" -Direction Outbound -Action Block -RemotePort 443 -Protocol TCP

# Mac
sudo pfctl -e -f /etc/pf.conf && cat <<'EOF' | sudo pfctl -f -
block out proto tcp from any to any port 443
EOF
```

Then re-run `/gate/health` — the agent should still report
`litellm.provider=ollama` with `status: ok`. Remove the block when
done.

---

## 5. Kubernetes (offline)

```bash
# On the connected machine
bash scripts/export-images.sh
bash scripts/export-helm.sh

# On the air-gapped machine
bash scripts/load-images.sh tryn-images-<timestamp>.tar.gz

helm install tryn-observed ./dist/tryn-observed-0.9.0.tgz \
  --set llm.mode=offline \
  --set llm.offline.ollamaUrl=http://ollama:11434 \
  -n tryn-observed
```

---

## 6. What works offline

Everything except:

- OPA bundle updates (Phase 9 will pull policy updates from a local
  mirror)
- Litellm traffic analytics (sent to the hosted LiteLLM dashboard;
  Phase 9 offline build disables this)
- Hugging Face model downloads at runtime (the model is bundled
  into the images; the hash-encoder fallback activates if the
  bundled model is missing)

Everything else works identically to online mode. Grafana, Kibana,
Postgres, Redis, Qdrant, Elasticsearch, Redpanda, Vault, Keycloak —
all run locally with no internet access.

---

## 7. Performance notes

Local models are slower than hosted models. Expect:

| operation                  | Groq (online)  | Ollama llama3.2:3b (offline) |
|----------------------------|----------------|------------------------------|
| Gate LiteLLM call (rare)   | 1-2 s          | 8-15 s                       |
| Heal RCA prompt             | 2-4 s          | 20-40 s                      |
| Embedding (BAAI/bge-m3)    | 50-100 ms      | 50-100 ms (local ONNX)       |

If a particular Heal cycle is too slow on Ollama, raise the fix-
memory similarity threshold so more cycles short-circuit to a
stored fix instead of running RCA. The threshold is
`fix_memory_similarity_threshold` in `.env` (default 0.85).

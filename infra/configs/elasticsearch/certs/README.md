# TLS certificates — DEV PLACEHOLDERS ONLY

The certificates in this directory (and in `infra/configs/nginx/certs/`) are
**self-signed development fixtures**. They exist so the stack comes up with TLS
enabled on a fresh checkout. They are **not** safe for production.

Private key material (`*.key`, `*.pem`, `*.p12`, `*.pfx`) is gitignored — only
the dev public certs are tracked.

## Production

Regenerate real certificates before deploying:

```bash
# Bring your own CA-issued material:
scripts/generate-certs.sh --from-ca /path/to/ca-dir

# Or issue via Let's Encrypt (HTTP-01):
scripts/generate-certs.sh --letsencrypt tryn.example.com
```

This writes the Elasticsearch/Kibana/Grafana certs here and mirrors the CA +
server certs into `infra/configs/nginx/certs/`. On Windows, prefix with
`MSYS_NO_PATHCONV=1`.

Never commit production private keys — keep them in Vault or a secrets mount
outside the repo.

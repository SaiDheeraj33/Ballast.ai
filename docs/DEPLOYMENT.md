# Deploying for free

The whole stack (Postgres, Redis, Temporal, API, 3 workers, sandbox, frontend) uses about 2.5 GB of RAM.
Running Ollama with `qwen2.5:3b` adds about 3 GB. The best free host is an **Oracle Cloud "Always Free" Ampere VM**
(up to 4 OCPU / 24 GB RAM, ARM64). All images used here are multi-arch.

## 1. Server
1. Create an Ubuntu 22.04 Ampere A1 instance (4 OCPU / 24 GB). Open ports 80 and 443 in the VCN security list and in `iptables`.
2. Install Docker: `curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker $USER`.
3. Copy this repository to the server (git clone or scp).

## 2. Configuration
```bash
cp .env.example .env
python3 -c "import secrets;print('BALLAST_JWT_SECRET='+secrets.token_urlsafe(48))" >> .env
python3 -c "from cryptography.fernet import Fernet;print('BALLAST_ENCRYPTION_KEY='+Fernet.generate_key().decode())" >> .env
# then edit .env:
#   BALLAST_ENV=production  BALLAST_COOKIE_SECURE=true  POSTGRES_PASSWORD=<random>
#   BALLAST_TEMPORAL_UI_URL=https://<your-domain>/temporal   (or keep the Temporal UI private)
```
With `BALLAST_ENV=production`, the app **refuses to start** if secrets are left at their defaults.

## 3. HTTPS
Get a free hostname (e.g. DuckDNS) and put Caddy in front of the frontend container:
```
your-name.duckdns.org {
    reverse_proxy localhost:3000
}
```
Caddy obtains and renews Let's Encrypt certificates automatically.
Don't publish ports 8000, 7233 or 8088 publicly. Remove those `ports:` entries in production or bind them to `127.0.0.1`.

## 4. Run
```bash
docker compose --profile ollama up -d --build
docker compose logs -f api worker
```

## 5. Operations
- **Backups:** `docker compose exec postgres pg_dumpall -U ballast | gzip > backup.sql.gz` (cron daily). This covers the app database and Temporal's `temporal` / `temporal_visibility` databases on the same server.
- **Scaling workers:** `docker compose up -d --scale worker=4`. Workers are stateless.
- **Upgrades:** run `docker compose build && docker compose up -d`. The `migrate` service applies Alembic migrations before the API starts.
- **Health probes:** `/api/v1/health/live` and `/api/v1/health/ready`. Metrics are at `/metrics` (API) and `:9100` (workers).

## Without a model on the server
Set `BALLAST_LLM_PROVIDER=openai`, `BALLAST_OPENAI_BASE_URL=https://api.groq.com/openai/v1` and a free Groq API key,
or `heuristic` to run fully deterministic. A 1 GB VM is then enough if you drop to one worker.

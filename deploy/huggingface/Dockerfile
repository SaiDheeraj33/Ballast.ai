# syntax=docker/dockerfile:1.7
# Ballast — all-in-one image for a Hugging Face Docker Space (or any single-container host).
# Runs Postgres, Redis, a Temporal dev server, the API, workers, mock services and nginx under supervisord,
# exposing everything on one port (7860). Build context: repository root.

FROM node:22-alpine AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ARG TEMPORAL_CLI_VERSION=1.3.0
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PGDATA=/data/postgres PATH="/usr/lib/postgresql/15/bin:${PATH}"

RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-15 redis-server nginx supervisor curl ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && curl -fsSL "https://github.com/temporalio/cli/releases/download/v${TEMPORAL_CLI_VERSION}/temporal_cli_${TEMPORAL_CLI_VERSION}_linux_amd64.tar.gz" \
    | tar -xz -C /usr/local/bin temporal \
 && temporal --version \
 && temporal server start-dev --help | grep -q -- "--ui-public-path"

WORKDIR /app
COPY backend/pyproject.toml ./
RUN mkdir -p ballast mock_services && touch ballast/__init__.py mock_services/__init__.py \
 && pip install . && rm -rf ballast mock_services build *.egg-info
COPY backend/ ./
RUN pip install --no-deps .

COPY --from=frontend /fe/dist /app/static
COPY deploy/huggingface/nginx.conf deploy/huggingface/supervisord.conf deploy/huggingface/start.sh deploy/huggingface/bootstrap.sh /app/deploy/

# Hugging Face runs containers as uid 1000; everything that writes must be owned by it.
# `tr -d` strips Windows line endings in case the repo was checked out with CRLF.
RUN useradd --create-home --uid 1000 user \
 && mkdir -p /data/postgres /data/redis /data/temporal /data/documents /data/run /data/log /data/nginx \
 && for f in /app/deploy/*; do tr -d '\015' < "$f" > "$f.tmp" && mv "$f.tmp" "$f"; done \
 && chmod +x /app/deploy/start.sh /app/deploy/bootstrap.sh \
 && chown -R user:user /data /app

USER user
ENV BALLAST_ENV=production \
    BALLAST_COOKIE_SECURE=true \
    BALLAST_DATABASE_URL=postgresql+asyncpg://ballast:ballast@127.0.0.1:5432/ballast \
    BALLAST_REDIS_URL=redis://127.0.0.1:6379/0 \
    BALLAST_TEMPORAL_HOST=127.0.0.1:7233 \
    BALLAST_TEMPORAL_UI_URL=/temporal \
    BALLAST_MOCK_SERVICES_URL=http://127.0.0.1:9000 \
    BALLAST_LLM_PROVIDER=heuristic \
    BALLAST_LLM_FALLBACK=heuristic \
    BALLAST_STORAGE_DIR=/data/documents \
    BALLAST_LOG_JSON=true

EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s CMD curl -fsS http://127.0.0.1:7860/api/v1/health/live || exit 1
CMD ["/app/deploy/start.sh"]

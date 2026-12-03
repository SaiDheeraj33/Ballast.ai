#!/bin/sh
# One-shot: wait for Postgres + Temporal, create the database, migrate, seed demo data, then start the app tier.
set -eu
cd /app

echo "[bootstrap] waiting for postgres"
until pg_isready -h 127.0.0.1 -p 5432 -U ballast >/dev/null 2>&1; do sleep 1; done
PGPASSWORD=ballast psql -h 127.0.0.1 -U ballast -d postgres -tc "SELECT 1 FROM pg_database WHERE datname='ballast'" | grep -q 1 \
  || PGPASSWORD=ballast psql -h 127.0.0.1 -U ballast -d postgres -c "CREATE DATABASE ballast" >/dev/null

echo "[bootstrap] migrating + seeding"
alembic upgrade head
python -m ballast.seed

echo "[bootstrap] waiting for temporal"
until temporal operator namespace describe --address 127.0.0.1:7233 default >/dev/null 2>&1; do sleep 1; done

echo "[bootstrap] starting app tier"
supervisorctl -c /app/deploy/supervisord.conf start mock api worker-1 worker-2 worker-ai nginx
echo "[bootstrap] ready"

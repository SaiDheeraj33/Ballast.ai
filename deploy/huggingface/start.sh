#!/bin/sh
# Container entrypoint: create secrets and the database cluster on first boot, then hand over to supervisord.
# Works for any single-container host: GitHub Codespaces (via .devcontainer), Hugging Face Spaces, a VM.
set -eu

# Secrets: explicit env vars win; otherwise generate once and persist next to the data, so a restarted
# container (e.g. a stopped/started codespace) can still decrypt what it stored and keeps sessions valid.
SECRETS=/data/secrets.env
if [ ! -f "$SECRETS" ]; then
  umask 077
  {
    echo "GEN_JWT_SECRET=$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
    echo "GEN_ENCRYPTION_KEY=$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
  } > "$SECRETS"
fi
. "$SECRETS"
export BALLAST_JWT_SECRET="${BALLAST_JWT_SECRET:-$GEN_JWT_SECRET}"
export BALLAST_ENCRYPTION_KEY="${BALLAST_ENCRYPTION_KEY:-$GEN_ENCRYPTION_KEY}"

if [ ! -s "$PGDATA/PG_VERSION" ]; then
  echo "ballast" > /tmp/pwfile
  initdb -D "$PGDATA" -U ballast --pwfile=/tmp/pwfile --auth=scram-sha-256 -E UTF8 >/dev/null
  rm -f /tmp/pwfile
  {
    echo "listen_addresses = '127.0.0.1'"
    echo "unix_socket_directories = '/data/run'"
    echo "max_connections = 200"
    echo "shared_buffers = 256MB"
    echo "fsync = off"
    echo "synchronous_commit = off"
  } >> "$PGDATA/postgresql.conf"
fi

# Stale pid/socket files survive a container stop and would block a clean restart.
rm -f /data/run/*.pid /data/run/*.sock "$PGDATA/postmaster.pid"

exec supervisord -c /app/deploy/supervisord.conf

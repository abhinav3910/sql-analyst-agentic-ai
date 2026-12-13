#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${1:-pg-retail}"
PG_PASSWORD="${PG_PASSWORD:-123456}"
PG_DATABASE="${PG_DATABASE:-retail_demo}"
PG_PORT="${PG_PORT:-5432}"

if command -v podman >/dev/null 2>&1; then
  RUNTIME="podman"
elif command -v docker >/dev/null 2>&1; then
  RUNTIME="docker"
else
  echo "Error: neither podman nor docker is installed." >&2
  exit 1
fi

echo "Using container runtime: $RUNTIME"

if $RUNTIME ps -a --format '{{.Names}}' | grep -qx "$CONTAINER_NAME"; then
  if $RUNTIME ps --format '{{.Names}}' | grep -qx "$CONTAINER_NAME"; then
    echo "[OK] Container '$CONTAINER_NAME' is already running."
  else
    echo "[START] Starting existing container '$CONTAINER_NAME'..."
    $RUNTIME start "$CONTAINER_NAME" >/dev/null
  fi
else
  echo "[CREATE] Creating PostgreSQL 16 container '$CONTAINER_NAME' on port $PG_PORT..."
  $RUNTIME run -d \
    --name "$CONTAINER_NAME" \
    -e POSTGRES_PASSWORD="$PG_PASSWORD" \
    -e POSTGRES_DB="$PG_DATABASE" \
    -p "${PG_PORT}:5432" \
    docker.io/library/postgres:16 >/dev/null
fi

echo "Waiting for PostgreSQL to accept connections..."
for _ in $(seq 1 30); do
  if $RUNTIME exec "$CONTAINER_NAME" pg_isready -U postgres >/dev/null 2>&1; then
    echo "[OK] PostgreSQL is ready."
    break
  fi
  sleep 1
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "$SCRIPT_DIR/seed_postgres.py" --url "postgresql+psycopg2://postgres:${PG_PASSWORD}@localhost:${PG_PORT}/${PG_DATABASE}"

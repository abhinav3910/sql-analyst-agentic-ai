#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SQL_ANALYST_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

PG_PASSWORD="${PG_PASSWORD:-123456}"
PG_DATABASE="${PG_DATABASE:-retail_demo}"
APP_PORT="${APP_PORT:-8000}"
PG_PORT="${PG_PORT:-5432}"
NETWORK_NAME="sql-analyst-net"
PG_CONTAINER="pg-retail"
APP_CONTAINER="sql-analyst-app"
IMAGE_NAME="sql-analyst:v1"

if command -v podman >/dev/null 2>&1; then
  RUNTIME="podman"
  HOST_ALIAS="host.containers.internal"
elif command -v docker >/dev/null 2>&1; then
  RUNTIME="docker"
  HOST_ALIAS="host.docker.internal"
else
  echo "Error: neither podman nor docker found on PATH." >&2
  exit 1
fi

if [[ "${1:-}" == "--down" ]]; then
  $RUNTIME rm -f "$APP_CONTAINER" "$PG_CONTAINER" >/dev/null 2>&1 || true
  echo "[OK] Containers removed."
  exit 0
fi

$RUNTIME network ls --format '{{.Name}}' | grep -qx "$NETWORK_NAME" || $RUNTIME network create "$NETWORK_NAME" >/dev/null
$RUNTIME build -t "$IMAGE_NAME" "$SQL_ANALYST_DIR"

if $RUNTIME ps -a --format '{{.Names}}' | grep -qx "$PG_CONTAINER"; then
  $RUNTIME start "$PG_CONTAINER" >/dev/null || true
  $RUNTIME network connect "$NETWORK_NAME" "$PG_CONTAINER" >/dev/null 2>&1 || true
else
  $RUNTIME run -d \
    --name "$PG_CONTAINER" \
    --network "$NETWORK_NAME" \
    -e POSTGRES_PASSWORD="$PG_PASSWORD" \
    -e POSTGRES_DB="$PG_DATABASE" \
    -p "${PG_PORT}:5432" \
    docker.io/library/postgres:16 >/dev/null
fi

$RUNTIME rm -f "$APP_CONTAINER" >/dev/null 2>&1 || true

ENV_ARGS=()
[[ -f "$SQL_ANALYST_DIR/.env" ]] && ENV_ARGS+=(--env-file "$SQL_ANALYST_DIR/.env")
[[ "$RUNTIME" == "docker" ]] && ENV_ARGS+=(--add-host "host.docker.internal:host-gateway")

mkdir -p "$SQL_ANALYST_DIR/data"
$RUNTIME run -d \
  --name "$APP_CONTAINER" \
  --network "$NETWORK_NAME" \
  -p "${APP_PORT}:8000" \
  "${ENV_ARGS[@]}" \
  -e "DATABASE_URL=postgresql+psycopg2://postgres:${PG_PASSWORD}@${PG_CONTAINER}:5432/${PG_DATABASE}" \
  -e "OLLAMA_BASE_URL=http://${HOST_ALIAS}:11434" \
  -e "AUTO_SEED_DEMO=true" \
  -v "$SQL_ANALYST_DIR/data:/app/data" \
  -v "$SQL_ANALYST_DIR/sample_data:/app/sample_data" \
  "$IMAGE_NAME" >/dev/null

echo "SQL Analyst is starting in $RUNTIME at http://localhost:$APP_PORT"
echo "Logs: $RUNTIME logs -f $APP_CONTAINER"

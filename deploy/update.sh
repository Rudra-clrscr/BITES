#!/usr/bin/env bash
# Update the Bite API to the latest main branch and restart it. Run from the repo root:
#   sudo bash deploy/update.sh
# The model lives in a Docker volume and is kept; a new OLLAMA_MODEL in deploy/.env is pulled.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -f "$REPO_DIR/deploy/docker-compose.yml" --env-file "$REPO_DIR/deploy/.env")
[[ $EUID -eq 0 ]] || { echo "Run as root: sudo bash deploy/update.sh" >&2; exit 1; }

git -C "$REPO_DIR" pull --ff-only
"${COMPOSE[@]}" pull ollama
bash "$REPO_DIR/deploy/model.sh"
"${COMPOSE[@]}" up -d --build
docker image prune -f >/dev/null

port="$(grep -E '^APP_PORT=' "$REPO_DIR/deploy/.env" | cut -d= -f2- || true)"
for _ in $(seq 40); do
  if curl -fsS "http://127.0.0.1:${port:-8090}/ready" >/dev/null 2>&1; then echo "Updated and ready."; exit 0; fi
  sleep 3
done
"${COMPOSE[@]}" logs --tail 60 bite-api
echo "The API is not ready after the update. Logs are above; /ready says:" >&2
curl -sS "http://127.0.0.1:${port:-8090}/ready" >&2 || true
exit 1

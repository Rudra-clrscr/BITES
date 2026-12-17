#!/usr/bin/env bash
# Update the Bite API to the latest main branch and restart it. Run from the clone's root:
#   cd /opt/bonc-bite      && sudo bash deploy/update.sh    # staging
#   cd /opt/bonc-bite-prod && sudo bash deploy/update.sh    # production (DEPLOY_ENV=prod)
# Staging: the model lives in a Docker volume and is kept; a new OLLAMA_MODEL in deploy/.env is
# pulled, BONC B&G AI is rebuilt, and Ollama and the API restart. Ollama is shared with production,
# so production Bites being written at that moment fail: update staging when production is quiet.
# Production: only its API is rebuilt and restarted. It uses whatever model staging has built.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
. "$REPO_DIR/deploy/_common.sh"
[[ $EUID -eq 0 ]] || die "Run as root: sudo bash deploy/update.sh"
[[ -f "$ENV_FILE" ]] || die "Missing deploy/.env. Copy deploy/.env.example (staging) or deploy/.env.prod.example (production) to deploy/.env and fill it in."
init_deploy_target
check_staging_ownership

git -C "$REPO_DIR" pull --ff-only
if [[ "$DEPLOY_ENV" == prod ]]; then
  ensure_shared_ollama
  "${COMPOSE[@]}" up -d --build bite-api
else
  "${COMPOSE[@]}" pull ollama
  bash "$REPO_DIR/deploy/model.sh"
  "${COMPOSE[@]}" up -d --build
fi
docker image prune -f >/dev/null

port="$(env_get APP_PORT "$DEFAULT_APP_PORT")"
for _ in $(seq 40); do
  if curl -fsS "http://127.0.0.1:$port/ready" >/dev/null 2>&1; then
    echo "Updated and ready ($DEPLOY_ENV, 127.0.0.1:$port)."; exit 0
  fi
  sleep 3
done
"${COMPOSE[@]}" logs --tail 60 bite-api
echo "The API is not ready after the update. Logs are above; /ready says:" >&2
curl -sS "http://127.0.0.1:$port/ready" >&2 || true
exit 1

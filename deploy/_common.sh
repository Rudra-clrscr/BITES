#!/usr/bin/env bash
# Shared by deploy/setup.sh, update.sh, model.sh and bench.sh. Sourced, not run.
# Needs REPO_DIR set first.

ENV_FILE="$REPO_DIR/deploy/.env"

say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33mWARNING:\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

# KEY=value from deploy/.env, without sourcing it; $2 when the key is missing or empty.
env_get() {
  local v=""
  if [[ -f "$ENV_FILE" ]]; then
    v="$(grep -E "^$1=" "$ENV_FILE" | tail -n1 | cut -d= -f2- || true)"
    v="${v%$'\r'}"
    v="${v%\"}"; v="${v#\"}"; v="${v%\'}"; v="${v#\'}"
  fi
  printf '%s' "${v:-${2:-}}"
}

# Which copy this clone is, from DEPLOY_ENV in deploy/.env. Sets DEPLOY_ENV (staging|prod), SITE
# (the nginx site / snippet name), DEFAULT_APP_PORT, COMPOSE_FILE, COMPOSE, SERVICE (the API's
# container name), OLLAMA_CONTAINER and OLLAMA_NETWORK.
#   staging  /opt/bonc-bite       its own Ollama, builds BONC B&G AI    port 8090  site bonc-bite
#   prod     /opt/bonc-bite-prod  uses staging's Ollama and model       port 8091  site bonc-bite-prod
init_deploy_target() {
  local raw
  raw="$(env_get DEPLOY_ENV staging | tr '[:upper:]' '[:lower:]')"
  case "$raw" in
    staging|stage)
      DEPLOY_ENV=staging; SITE=bonc-bite; DEFAULT_APP_PORT=8090
      COMPOSE_FILE="$REPO_DIR/deploy/docker-compose.yml"
      SERVICE=bonc-bite-bite-api-1 ;;
    prod|production)
      DEPLOY_ENV=prod; SITE=bonc-bite-prod; DEFAULT_APP_PORT=8091
      COMPOSE_FILE="$REPO_DIR/deploy/docker-compose.prod.yml"
      SERVICE=bonc-bite-prod-bite-api-1 ;;
    *) die "DEPLOY_ENV in deploy/.env must be staging or prod (got '$raw')." ;;
  esac
  COMPOSE=(docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE")
  # Staging's Ollama, which prod calls (docker-compose.prod.yml). Only change these if the staging
  # copy runs under another Compose project name than bonc-bite.
  OLLAMA_CONTAINER="$(env_get OLLAMA_CONTAINER bonc-bite-ollama-1)"
  OLLAMA_NETWORK="$(env_get OLLAMA_NETWORK bonc-bite_default)"
}

# Stops a second clone from taking over the staging containers. Both clones would otherwise run
# Compose project "bonc-bite", and an up -d from the prod clone would restart staging with prod's
# deploy/.env (prod database, prod backend).
check_staging_ownership() {
  [[ "$DEPLOY_ENV" == staging ]] || return 0
  command -v docker >/dev/null 2>&1 || return 0
  local dir
  dir="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' \
    bonc-bite-bite-api-1 2>/dev/null || true)"
  [[ -z "$dir" ]] && return 0
  dir="${dir%/}"; dir="${dir%/deploy}"
  [[ "$dir" == "$REPO_DIR" ]] \
    || die "Staging (bonc-bite) already runs from $dir. For the production copy, set DEPLOY_ENV=prod in this clone's deploy/.env (copy deploy/.env.prod.example)."
}

# Prod has no Ollama of its own: staging's container must be running and hold the Bite model.
ensure_shared_ollama() {
  [[ "$DEPLOY_ENV" == prod ]] || return 0
  local bite_model running
  bite_model="$(env_get BITE_MODEL bonc-bg-ai)"
  docker network inspect "$OLLAMA_NETWORK" >/dev/null 2>&1 \
    || die "Docker network '$OLLAMA_NETWORK' does not exist. Set up the staging copy (/opt/bonc-bite) first: prod uses its Ollama."
  running="$(docker inspect -f '{{.State.Running}}' "$OLLAMA_CONTAINER" 2>/dev/null || true)"
  [[ "$running" == true ]] \
    || die "Staging's Ollama container '$OLLAMA_CONTAINER' is not running. Start the staging copy first: cd /opt/bonc-bite && sudo docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d"
  docker exec "$OLLAMA_CONTAINER" ollama list 2>/dev/null | awk 'NR>1 {print $1}' | grep -qE "^$bite_model(:latest)?\$" \
    || die "Staging's Ollama has no model '$bite_model'. Build it in the staging copy: cd /opt/bonc-bite && sudo bash deploy/model.sh"
}

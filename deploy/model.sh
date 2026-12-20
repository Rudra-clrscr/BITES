#!/usr/bin/env bash
# Pull OLLAMA_MODEL (the base model) and build the Bite model, BONC B&G AI, from it under the
# Ollama name BITE_MODEL (default "bonc-bg-ai") = OLLAMA_MODEL + deploy/bite.Modelfile (sampling set up for Bites) + this server's thread count and context
# size. Ollama's OpenAI-compatible endpoint, which the Bite API uses, cannot take those per
# request, so they live in the model. It shares the weights: no extra disk.
# Called by setup.sh and update.sh; by hand, after changing OLLAMA_NUM_THREAD / OLLAMA_NUM_CTX:
#   sudo bash deploy/model.sh && sudo docker compose -f deploy/docker-compose.yml --env-file deploy/.env restart bite-api
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
. "$REPO_DIR/deploy/_common.sh"
init_deploy_target
[[ "$DEPLOY_ENV" == staging ]] \
  || die "This is the production copy: it uses staging's model. Run model.sh in the staging clone (/opt/bonc-bite), then restart prod's API: sudo docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env restart bite-api"
check_staging_ownership

MODEL="$(env_get OLLAMA_MODEL qwen3.5:2b-q4_K_M)"
BITE_MODEL="$(env_get BITE_MODEL bonc-bg-ai)"
THREADS="$(env_get OLLAMA_NUM_THREAD 4)"   # 4: shares 8 vCPUs with BONC_Legal (deploy/.env.example)
CTX="$(env_get OLLAMA_NUM_CTX 6144)"
[[ "$THREADS" =~ ^[0-9]+$ ]] || { echo "OLLAMA_NUM_THREAD must be a number" >&2; exit 1; }
[[ "$CTX" =~ ^[0-9]+$ ]] || { echo "OLLAMA_NUM_CTX must be a number" >&2; exit 1; }

"${COMPOSE[@]}" up -d ollama
for _ in $(seq 60); do
  "${COMPOSE[@]}" exec -T ollama ollama list >/dev/null 2>&1 && break
  sleep 2
done

echo "Pulling $MODEL"
"${COMPOSE[@]}" exec -T ollama ollama pull "$MODEL"

# The project Modelfile with its FROM line pointed at OLLAMA_MODEL.
modelfile="$(sed "s|^FROM .*|FROM $MODEL|" "$REPO_DIR/deploy/bite.Modelfile")
PARAMETER num_ctx $CTX"
if (( THREADS > 0 )); then
  modelfile+="
PARAMETER num_thread $THREADS"
fi
echo "Creating $BITE_MODEL (BONC B&G AI) from $MODEL (threads: $THREADS, 0 = Ollama's choice; context: $CTX)"
printf '%s\n' "$modelfile" | "${COMPOSE[@]}" exec -T ollama \
  sh -c 'cat > /tmp/Modelfile.bite && ollama create "$1" -f /tmp/Modelfile.bite' _ "$BITE_MODEL"

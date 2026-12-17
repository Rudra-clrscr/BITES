#!/usr/bin/env bash
# Find the best OLLAMA_NUM_THREAD for THIS box. Runs a Bite-sized request (an article-length
# prompt, ~150 tokens of answer) at several thread counts and prints Ollama's own speeds:
#   read   prompt processing, tokens/s  -> time to first token ~ prompt tokens / this
#   write  generation, tokens/s         -> a ~250-token Bite at 8 t/s is ~30 s
# Pick the count with the best write speed, put it in OLLAMA_NUM_THREAD in deploy/.env, then
# (on a box shared with BONC_Legal, keep the two counts together within nproc - deploy/README.md)
#   sudo bash deploy/model.sh && sudo docker compose -f deploy/docker-compose.yml --env-file deploy/.env restart bite-api
# Run it when no Bites are being made (it shares the model), and twice: Contabo vCPUs are shared,
# and a noisy neighbour shows up as a big difference between runs.
#
#   sudo bash deploy/bench.sh            # tries nproc-4 .. nproc
#   sudo bash deploy/bench.sh 4 6 8      # tries these
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
. "$REPO_DIR/deploy/_common.sh"
init_deploy_target
[[ "$DEPLOY_ENV" == staging ]] || die "Run bench.sh in the staging clone (/opt/bonc-bite): the production copy has no Ollama of its own."
MODEL="$(grep -E '^OLLAMA_MODEL=' "$ENV_FILE" | tail -n1 | cut -d= -f2- || true)"
MODEL="${MODEL:-qwen3.5:2b}"
BITE_MODEL="$(grep -E '^BITE_MODEL=' "$ENV_FILE" | tail -n1 | cut -d= -f2- || true)"
BITE_MODEL="${BITE_MODEL:-bonc-bg-ai}"

if (($#)); then THREADS="$*"; else
  n="$(nproc)"; THREADS="$(seq -s' ' "$((n > 4 ? n - 4 : 1))" "$n")"
fi
echo "# $(date -Is) $(hostname) - $(nproc) vCPU - $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2)"
echo "# model: $MODEL   threads tried: $THREADS"

# The API container has Python; Ollama is reachable from it as http://ollama:11434.
"${COMPOSE[@]}" exec -T bite-api python - "$MODEL" $THREADS <<'PY'
import json, sys, urllib.request
model, threads = sys.argv[1], [int(t) for t in sys.argv[2:]]
article = ("The state government on Monday approved a Rs 2,400 crore plan to replace 1.2 lakh "
           "diesel irrigation pumps with solar pumps over three years. Farmers will pay 10 per cent "
           "of the cost, the Centre 30 per cent and the state the rest. ") * 12
def run(n):
    body = {"model": model, "stream": False, "think": False,
            "prompt": "Summarise this article in 120 words.\n\n" + article,
            "options": {"num_thread": n, "num_predict": 150, "temperature": 0.3, "num_ctx": 4096}}
    req = urllib.request.Request("http://ollama:11434/api/generate", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=600))
    rate = lambda c, d: c / (d / 1e9) if d else 0.0
    return (r.get("prompt_eval_count", 0), rate(r.get("prompt_eval_count", 0), r.get("prompt_eval_duration", 0)),
            r.get("eval_count", 0), rate(r.get("eval_count", 0), r.get("eval_duration", 0)))
print(f"{'threads':>7}  {'prompt tok':>10}  {'read t/s':>8}  {'written':>7}  {'write t/s':>9}")
for n in threads:
    run(n)                      # warm-up: the first request after a thread change reloads the model
    p, pr, e, er = run(n)
    print(f"{n:>7}  {p:>10}  {pr:>8.1f}  {e:>7}  {er:>9.1f}", flush=True)
PY
echo "# The API's model, BONC B&G AI ($BITE_MODEL), is reloaded with its own thread count on the next Bite."

# Deploying the Bite API

The same layout as BONC_Legal: Docker Compose runs two containers on one CPU VPS.

| Container | Listens on | Who may call it |
|---|---|---|
| `ollama`: the model, BONC B&G AI (`bonc-bg-ai`) | inside Docker only, no published port | only `bite-api` |
| `bite-api`: this repo's `bite_service/` (gunicorn, 1 worker) | `127.0.0.1:8090`, behind nginx with HTTPS | anyone: the API is open (set `SERVICE_TOKEN` to require a bearer token) |

**These steps have not been run on a server yet.** They are written for Ubuntu 24.04.

## Install

```bash
sudo git clone <this repo> /opt/bonc-bite
cd /opt/bonc-bite && sudo cp deploy/.env.example deploy/.env && sudo nano deploy/.env
#   DOMAIN         a DNS A record pointing at this server, e.g. bite.<company domain>
#   SERVICE_TOKEN  leave empty for an open API, or openssl rand -hex 32 to require
#                  Authorization: Bearer <token> on every /v1/bite call
sudo bash deploy/setup.sh
```

`setup.sh` takes these steps:
1. Checks the box: about 4.5 GB of free RAM and 9 GB of free disk.
2. Installs Docker, nginx and certbot if they are missing.
3. Pulls the base model and builds BONC B&G AI, `bonc-bg-ai` (see below).
4. Builds and starts the API, and stops if `/ready` doesn't show the model ready (or, with a
   `SERVICE_TOKEN`, doesn't show `service_auth: enforced`).
5. Loads the model into memory.
6. Adds an nginx site for `DOMAIN` and gets a Let's Encrypt certificate.

It never touches other nginx sites or containers, so it can share a server with BONC_Legal.
Each app then runs its own Ollama and holds its own model in RAM: Bite needs about 3 GB, BONC_Legal
its own share. Both apps share the CPU, so a Bite is slower while a resume is being read.
`setup.sh` is safe to re-run.

## Sharing a domain (e.g. under BONC_Legal's `/svm/`)

To serve the API under a path of a domain that another site on the server already serves with
HTTPS, set in `deploy/.env`:

```
DOMAIN=<the shared domain>
URL_PREFIX=/svm/bites
```

The API is then at `https://<DOMAIN>/svm/bites/...` (Swagger at `/svm/bites/docs`), and the rest
of the domain is untouched. `setup.sh` gets no certificate and adds no site; it writes
`/etc/nginx/snippets/bonc-bite.conf` and prints the one line to add to the shared site's HTTPS
(`listen 443`) server block yourself:

```
include snippets/bonc-bite.conf;
```

Then `sudo nginx -t && sudo systemctl reload nginx` and run `setup.sh` again to check it. nginx
uses the longest matching path, so `/svm/bites/` goes to this API even next to BONC_Legal's `/svm/`.

## The model

`deploy/model.sh` builds BONC B&G AI, under the Ollama name `bonc-bg-ai` (`BITE_MODEL`), from three parts:
- the base model, `OLLAMA_MODEL` (`qwen3.5:2b`),
- `deploy/bite.Modelfile`, which sets the sampling for Bites,
- this server's `OLLAMA_NUM_THREAD` and `OLLAMA_NUM_CTX`.

The thread count and context size live in the model because the OpenAI-compatible endpoint
the API uses can't take them per request. `setup.sh` and `update.sh` run it. Run it by hand
after changing those two settings:

```bash
sudo bash deploy/model.sh
sudo docker compose -f deploy/docker-compose.yml --env-file deploy/.env restart bite-api
```

| `OLLAMA_MODEL` | Size | On the sample articles | Speed on CPU |
|---|---|---|---|
| `qwen3.5:2b` (default) | Q8_0, 2.7 GB | no invented numbers, clean Hindi | 15.7 tokens/s written (laptop, 6 threads) |
| `qwen3.5:2b-q4_K_M` (BONC_Legal's) | 1.9 GB | invented a figure in a headline, misspelt Hindi words | 27.8 tokens/s, ~1.8x faster |

A Bite is 300–1,100 written tokens, including any retry. BONC_Legal measured q4_K_M writing
about 11 tokens/s on its VPS. At that rate expect about 1–2 minutes per Bite with Q8_0, and
30–70 s with q4_K_M. Measure the real box:

```bash
sudo bash deploy/bench.sh          # prompt and write speed at several thread counts
```

Put the thread count with the best write speed into `OLLAMA_NUM_THREAD`, then run `model.sh` as
above. Run the benchmark twice: Contabo vCPUs are shared.

**On a box shared with BONC_Legal** (the stage VPS: 8 vCPUs), keep the two models' thread counts
at or under the vCPU count: `OLLAMA_NUM_THREAD=4` here (the default) and in BONC_Legal's
`deploy/.env`. The fastest count for one model alone is the wrong one here. When a Bite and a
resume ran at the same time with 6 threads each, both fell to about 1 token/s: the resume took
6.5 minutes instead of 2, and the Bite ran past the caller's timeout and was cancelled. With
4 + 4, measured on 16 Dec 2026 with both running at once: the resume wrote 7.6 tokens/s (2 min
in all) and the Bite finished in 2 min.

The Modelfile replaces Qwen3.5's own defaults (temperature 1, top_p 0.95, presence_penalty 1.5),
which are its thinking-mode settings. It uses a low temperature, Qwen's non-thinking top_p and
top_k, and no presence penalty. With Qwen's default penalty of 1.5, Bites dropped figures from
the article: an Advanced Bite used 4 of 7 facts, against 8 of 12 without it. Thinking is turned
off per request (`llm.extra_body.reasoning_effort: none` in `bite_service/config/settings.yaml`).

## Update

```bash
cd /opt/bonc-bite && sudo bash deploy/update.sh
```

`update.sh` pulls `main`, pulls a newer Ollama image and any new `OLLAMA_MODEL`, rebuilds the
Bite model, restarts both containers, and waits for `/ready`.

## Checks

```bash
curl -s https://<DOMAIN>/ready | jq .Data     # status "ready", model "BONC B&G AI"
# API docs (Swagger UI): https://<DOMAIN>/docs   spec: https://<DOMAIN>/openapi.yaml
sudo docker compose -f deploy/docker-compose.yml logs -f bite-api
```

`/ready` answers 503 when Ollama is down or doesn't have the Bite model.

nginx passes on only `/v1/bite/`, `/ready` and `/health`. It doesn't buffer, so the SSE preview
streams, and it waits up to 900 s, enough for `"Wait": true` behind a queue. Ollama's port is
never published. To limit HTTPS to the .NET server, replace the `Nginx Full` firewall rule that
`setup.sh` adds:

```bash
sudo ufw delete allow 'Nginx Full'
sudo ufw allow 80/tcp                                              # Let's Encrypt renewals
sudo ufw allow from <DOTNET_SERVER_IP> to any port 443 proto tcp
```

## Files

| File | What |
|---|---|
| `docker-compose.yml` | The two containers |
| `.env.example` | Copy to `deploy/.env` (git-ignored): domain, token, model, threads |
| `setup.sh` / `update.sh` | First install / update |
| `model.sh` | Pulls the base model and builds BONC B&G AI (`bonc-bg-ai`) |
| `bite.Modelfile` | The Bite model's settings |
| `bench.sh` | Thread-count benchmark |
| `nginx-bonc-bite.conf` | nginx site template (setup.sh fills it in) |
| `gunicorn.conf.py` | API process settings: exactly one worker (the job queue is in-process) |
| `llama-server/` | The earlier plan (llama.cpp + Gemma 4 E4B under systemd), not used. Kept for reference. |

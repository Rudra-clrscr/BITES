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

## Production copy (`boncaiprodapi.boncnetwork.com/svm/bites`)

Production runs on the same server as staging, in a second clone, the same way BONC_Legal's
production copy does. `boncaiprodapi.boncnetwork.com` already serves BONC_Legal's production
resume autofill (`/svm/`) and the AI moderation API. The Bite API goes under `/svm/bites` and
leaves both untouched.

| | Staging | Production |
|---|---|---|
| URL | `https://boncaistageapi.boncnetwork.com/svm/bites` | `https://boncaiprodapi.boncnetwork.com/svm/bites` |
| Clone | `/opt/bonc-bite` | `/opt/bonc-bite-prod` |
| `deploy/.env` from | `.env.example` | `.env.prod.example` (`DEPLOY_ENV=prod`) |
| Compose | `docker-compose.yml`, project `bonc-bite` | `docker-compose.prod.yml`, project `bonc-bite-prod` |
| Containers | `bonc-bite-ollama-1`, `bonc-bite-bite-api-1` | `bonc-bite-prod-bite-api-1` only |
| Port (127.0.0.1) | 8090 | 8091 |
| nginx snippet | `snippets/bonc-bite.conf` | `snippets/bonc-bite-prod.conf` |
| Backend and database | staging | production |

**Production has no Ollama of its own.** It calls staging's `bonc-bite-ollama-1` over the
`bonc-bite_default` network and uses the model staging built. A second Ollama would hold another
~3 GB copy of the model and add 4 more threads to a box whose 8 vCPUs already run 4 for the Bite
model and 4 for the resume model. Above 8, every model on the box drops to about 1 token/s.
What sharing means:
- Staging must be running for production to work.
- Ollama makes one Bite at a time, so a production Bite waits while a staging one is written.
  Production's `EstimatedWaitSec` counts only production's own queue.
- Model changes (`OLLAMA_NUM_THREAD`, `bite.Modelfile`, `OLLAMA_MODEL`) are made in the staging
  clone and apply to both. `model.sh` and `bench.sh` refuse to run in the production clone.
- A staging `update.sh` can restart Ollama: production Bites being written at that moment fail.
  Update staging when production is quiet.
- The prompts and code are each clone's own: production runs the commit its clone is on.

### Install

The staging copy must be running first.

```bash
sudo git clone https://github.com/Rudra-clrscr/BITES.git /opt/bonc-bite-prod
cd /opt/bonc-bite-prod && sudo cp deploy/.env.prod.example deploy/.env && sudo nano deploy/.env
#   BONC_BACKEND_URL  the production backend (BONC_Legal's prod copy calls the same one:
#                     sudo grep LEGAL_AUTH_VERIFY_URL /opt/bonc-legal-prod/deploy/.env)
#   BITE_DB_*         the production database and the service's own login on it
sudo bash deploy/setup.sh
```

The first run checks staging's Ollama and model, builds and starts the production API, and writes
`/etc/nginx/snippets/bonc-bite-prod.conf`. It then prints the site file that serves
`boncaiprodapi.boncnetwork.com` (BONC_Legal's `bonc-legal-prod`) and stops. Add one line to that
file's HTTPS (`listen 443`) server block, next to the other `include snippets/...` lines:

```
include snippets/bonc-bite-prod.conf;
```

Add it once: a second copy of the line makes nginx refuse to start, which takes down every API on
the domain. Then:

```bash
sudo nginx -t && sudo systemctl reload nginx
sudo bash deploy/setup.sh          # again: checks https://boncaiprodapi.boncnetwork.com/svm/bites/ready
```

**Saving to the production database.** `db/bite_save_schema.sql` and `db/bite_service_login.sql`
start with `USE RN_BoncNetwork_Staging`. To run them against production, change that line to the
production database's name. Until `BONC_BACKEND_URL` and `BITE_DB_*` are set, the production API
makes Bites, and `POST /v1/bite/draft/save` answers 503.

### Update and run

```bash
cd /opt/bonc-bite-prod && sudo bash deploy/update.sh    # pulls main, rebuilds and restarts the API only
sudo docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env logs -f bite-api
curl -s https://boncaiprodapi.boncnetwork.com/svm/bites/ready
```

In the production clone every `docker compose` command takes `-f deploy/docker-compose.prod.yml`.
If either clone is run without the right `DEPLOY_ENV`, the scripts stop instead of taking over the
other copy's containers.

## The model

`deploy/model.sh` builds BONC B&G AI, under the Ollama name `bonc-bg-ai` (`BITE_MODEL`), from three parts:
- the base model, `OLLAMA_MODEL` (`qwen3.5:2b`),
- `deploy/bite.Modelfile`, which sets the sampling for Bites,
- this server's `OLLAMA_NUM_THREAD` and `OLLAMA_NUM_CTX`.

It then builds the translation model, BONC B&G AI Translate, under `bonc-translate`
(`TRANSLATE_MODEL`): Tencent Hy-MT3 1.8B (`TRANSLATE_BASE_MODEL`, Apache 2.0, 1.35 GB, 102
languages), a model made only to translate, with `deploy/translate.Modelfile` and the same thread
count. It makes every translation but Hinglish, which BONC B&G AI writes (Hy-MT3 writes Hindi only
in Devanagari). There is no fallback: if it is missing or fails, the translation fails, so
`model.sh` stops if it cannot build it, and the API does not start without `TRANSLATE_MODEL`.
On 4 CPU threads (31 Dec 2026) a Bite and its card took 16-17 s into Hindi, 10 s into Danish, and
29-42 s into Kannada, Punjabi, Odia and Malayalam (more tokens per word); BONC B&G AI (q4_K_M)
took 40-77 s into Hindi, with far more wrong words.

The Ollama container keeps both models loaded (`OLLAMA_MAX_LOADED_MODELS: "2"` in
`docker-compose.yml`, about 1.4 GB more memory). With one, every switch between a Bite and a
translation unloaded one model and loaded the other: the first translation after deploy took 67 s
against 40-49 s warm, so each switch cost the second request around 10-20 s.

Both models use `OLLAMA_NUM_THREAD` threads. Each copy runs one job at a time, but staging and
production share this Ollama: a staging Bite and a production translation can run at the same
time (two different models), 4 + 4 threads next to BONC_Legal's 4. If that slows the box, set
`OLLAMA_MAX_LOADED_MODELS: "1"` and recreate the Ollama container: one model at a time, at the
cost of the swap above.

Check both are loaded with `sudo docker exec bonc-bite-ollama-1 ollama ps`.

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

nginx passes on only `/v1/bite/`, `/docs`, `/admin` (the Bites admin page), `/ready` and `/health`. It doesn't buffer, so the SSE preview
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
| `docker-compose.yml` | The two containers (staging) |
| `docker-compose.prod.yml` | Production: the API only, on staging's Ollama |
| `.env.example` / `.env.prod.example` | Copy to `deploy/.env` (git-ignored): staging / production |
| `setup.sh` / `update.sh` | First install / update (either copy, from `DEPLOY_ENV`) |
| `_common.sh` | Shared by the scripts: reads `deploy/.env`, picks staging or production |
| `model.sh` | Pulls the base model and builds BONC B&G AI (`bonc-bg-ai`) |
| `bite.Modelfile` | The Bite model's settings |
| `translate.Modelfile` | The translation model's settings and its chat template |
| `bench.sh` | Thread-count benchmark |
| `nginx-bonc-bite.conf` | nginx site template (setup.sh fills it in) |
| `gunicorn.conf.py` | API process settings: exactly one worker (the job queue is in-process) |
| `llama-server/` | The earlier plan (llama.cpp + Gemma 4 E4B under systemd), not used. Kept for reference. |

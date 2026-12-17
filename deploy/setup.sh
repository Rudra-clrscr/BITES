#!/usr/bin/env bash
# First-time install of the BONC Bite API on an Ubuntu server (target: Ubuntu 24.04, CPU only).
# The same shape as BONC_Legal's deploy/setup.sh.
#
#   sudo git clone <this repo> /opt/bonc-bite
#   cd /opt/bonc-bite && sudo cp deploy/.env.example deploy/.env && sudo nano deploy/.env
#   sudo bash deploy/setup.sh
#
# Production copy on the same server (uses staging's Ollama and model; see deploy/README.md):
#   sudo git clone <this repo> /opt/bonc-bite-prod
#   cd /opt/bonc-bite-prod && sudo cp deploy/.env.prod.example deploy/.env && sudo nano deploy/.env
#   sudo bash deploy/setup.sh
#
# It installs Docker / nginx / certbot if missing, starts Ollama and the Bite API in Docker (the API
# bound to 127.0.0.1, Ollama not published at all), pulls the model, adds an nginx site for $DOMAIN
# and gets a Let's Encrypt certificate. It never stops or edits other nginx sites or containers
# (BONC_Legal can live on the same box); it stops instead if something other than nginx holds
# ports 80/443. Safe to re-run.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
. "$REPO_DIR/deploy/_common.sh"

[[ $EUID -eq 0 ]] || die "Run as root: sudo bash deploy/setup.sh"
[[ -f "$ENV_FILE" ]] || die "Missing deploy/.env. Copy deploy/.env.example (staging) or deploy/.env.prod.example (production) to deploy/.env and fill it in."
init_deploy_target
COMPOSE_REL="${COMPOSE_FILE#"$REPO_DIR"/}"

DOMAIN="$(env_get DOMAIN)"
EMAIL="$(env_get CERTBOT_EMAIL)"
# Optional: serve the API under a path of a domain another nginx site already serves (e.g. /svm/bites).
PREFIX="$(env_get URL_PREFIX)"; PREFIX="${PREFIX%/}"
TOKEN="$(env_get SERVICE_TOKEN)"
APP_PORT="$(env_get APP_PORT "$DEFAULT_APP_PORT")"
MODEL="$(env_get OLLAMA_MODEL qwen3.5:2b)"
BITE_MODEL="$(env_get BITE_MODEL bonc-bg-ai)"

[[ -n "$DOMAIN" && "$DOMAIN" != "bite.example.com" ]] || die "Set DOMAIN in deploy/.env"
[[ -z "$PREFIX" || "$PREFIX" =~ ^(/[A-Za-z0-9._~-]+)+$ ]] || die "URL_PREFIX must look like /svm/bites (or be empty)"
if [[ "$EMAIL" == *@example.com ]]; then EMAIL=""; fi
# SERVICE_TOKEN is optional: empty leaves the API open to all (the BONC setup); set, it must be
# long and random, and every /v1/bite call must send it.
if [[ -n "$TOKEN" ]]; then
  (( ${#TOKEN} >= 32 )) && [[ "$TOKEN" != CHANGE_ME* ]] \
    || die "SERVICE_TOKEN in deploy/.env is too short: use openssl rand -hex 32, or leave it empty for an open API"
fi
[[ "$APP_PORT" =~ ^[0-9]+$ ]] || die "APP_PORT must be a number"
check_staging_ownership

say "Checking the server ($DEPLOY_ENV copy, nginx $SITE, port $APP_PORT)"
. /etc/os-release
[[ "${ID:-}" == ubuntu ]] || warn "Written for Ubuntu; this is ${PRETTY_NAME:-unknown}."
avail_mb="$(free -m | awk '/^Mem:/ {print $7}')"
total_mb="$(free -m | awk '/^Mem:/ {print $2}')"
disk_gb="$(df -BG --output=avail "$REPO_DIR" | tail -n1 | tr -dc 0-9)"
echo "CPUs: $(nproc) | RAM: ${avail_mb} MB free of ${total_mb} MB | Disk free: ${disk_gb} GB"
if [[ "$DEPLOY_ENV" == prod ]]; then
  # Only the API: the model is staging's, already in memory.
  (( avail_mb >= 600 )) || warn "About 600 MB of free RAM is needed for the API. With ${avail_mb} MB free the server may swap."
  (( disk_gb >= 2 )) || die "At least 2 GB of free disk is needed (API image ~0.3 GB, build cache)."
else
  (( avail_mb >= 4500 )) || warn "About 4.5 GB of free RAM is needed (the model ~3 GB, the API and Docker the rest). With ${avail_mb} MB free the server may swap."
  (( disk_gb >= 9 )) || die "At least 9 GB of free disk is needed (Ollama image ~3 GB, model ~3 GB, API image ~0.3 GB)."
fi

port_owner() { ss -Hltnp "sport = :$1" 2>/dev/null | grep -o 'users:(("[^"]*"' | head -n1 | cut -d'"' -f2; }
for p in 80 443; do
  owner="$(port_owner "$p")"
  if [[ -n "$owner" && "$owner" != nginx ]]; then
    die "Port $p is used by '$owner', not nginx. Put the Bite API behind '$owner' by hand (proxy to 127.0.0.1:$APP_PORT, buffering off for SSE) or move '$owner' behind nginx."
  fi
done
if ss -Hltn "sport = :$APP_PORT" | grep -q . && ! "${COMPOSE[@]}" ps --status running bite-api 2>/dev/null | grep -q bite-api; then
  die "Port $APP_PORT is already in use on this server. Pick another APP_PORT in deploy/.env."
fi

say "Installing missing packages (Docker, nginx, certbot)"
pkgs=()
docker compose version >/dev/null 2>&1 || pkgs+=(docker.io docker-compose-v2)
command -v nginx >/dev/null || pkgs+=(nginx)
command -v certbot >/dev/null || pkgs+=(certbot)
dpkg -s python3-certbot-nginx >/dev/null 2>&1 || pkgs+=(python3-certbot-nginx)
if ((${#pkgs[@]})); then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y "${pkgs[@]}"
fi
systemctl enable --now docker nginx

if [[ "$DEPLOY_ENV" == prod ]]; then
  say "Checking staging's Ollama ($OLLAMA_CONTAINER), which the production copy uses"
  ensure_shared_ollama
  echo "$OLLAMA_CONTAINER is running and has $BITE_MODEL."
else
  say "Starting Ollama and pulling the model ($MODEL)"
  bash "$REPO_DIR/deploy/model.sh"
fi

say "Building and starting the Bite API"
"${COMPOSE[@]}" up -d --build bite-api
echo -n "Waiting for the API"
for i in $(seq 60); do
  if curl -fsS "http://127.0.0.1:$APP_PORT/health" >/dev/null 2>&1; then echo " up"; break; fi
  (( i == 60 )) && { echo; "${COMPOSE[@]}" logs --tail 60 bite-api; die "The API did not come up. Logs are above."; }
  echo -n "."; sleep 3
done
ready="$(curl -sS "http://127.0.0.1:$APP_PORT/ready" || true)"
if [[ -n "$TOKEN" ]]; then
  grep -q '"service_auth": *"enforced"' <<<"$ready" || die "/ready does not report service_auth \"enforced\": $ready"
fi
grep -q '"status": *"ready"' <<<"$ready" || die "The API is up but the model is not ready: $ready"

say "Loading the model into memory (the first Bite would otherwise pay for it)"
# </dev/null: without a terminal, `ollama run` also reads its stdin as part of the prompt and
# would wait for input forever. --think=false: a quick answer, as the API asks for (no thinking).
# Prod: staging's Ollama, which keeps the model loaded anyway.
if [[ "$DEPLOY_ENV" == prod ]]; then warm=(docker exec -i "$OLLAMA_CONTAINER")
else warm=("${COMPOSE[@]}" exec -T ollama); fi
if "${warm[@]}" ollama run --think=false "$BITE_MODEL" "Say OK." </dev/null >/dev/null; then
  echo "Loaded."
else
  warn "Could not warm the model up; the first Bite will load it instead."
fi

sites_for_domain() {
  grep -lsE "(^|[[:space:];{])server_name[^;]*[[:space:]]${DOMAIN//./[.]}([[:space:]]|;)" \
    /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf 2>/dev/null | grep -v "/$SITE\$" || true
}

if [[ -n "$PREFIX" ]]; then
  # --- Shared domain: the Bite API under https://$DOMAIN$PREFIX/ on another app's nginx site ----
  say "Adding the Bite API under https://$DOMAIN$PREFIX/ (a path of an existing site)"
  host_sites="$(sites_for_domain)"
  [[ -n "$host_sites" ]] || die "No nginx site serves $DOMAIN yet. URL_PREFIX puts the Bite API under a path of an existing site; leave URL_PREFIX empty to give it its own site and certificate."
  mkdir -p /etc/nginx/snippets
  snippet=/etc/nginx/snippets/$SITE.conf
  sed -e "s#__PREFIX__#$PREFIX#g" -e "s/__APP_PORT__/$APP_PORT/g" \
    "$REPO_DIR/deploy/nginx-bonc-bite-location.conf" > "$snippet"
  if [[ -L "/etc/nginx/sites-enabled/$SITE" ]]; then
    rm -f "/etc/nginx/sites-enabled/$SITE"   # the Bite API's own site from a run without URL_PREFIX
    echo "Removed the Bite API's own nginx site (not used with URL_PREFIX)."
  fi
  if ! grep -qsE "^[[:space:]]*include[[:space:]]+(/etc/nginx/)?snippets/$SITE[.]conf;" /etc/nginx/sites-enabled/*; then
    nginx -t && systemctl reload nginx
    cat <<EOF

One manual step left. Open the site that serves $DOMAIN:

    sudo nano $(echo $host_sites | awk '{print $1}')

Inside its HTTPS server block (the one with "listen 443 ssl" and "server_name $DOMAIN"),
add this line next to the other "location" / "include snippets/..." lines:

    include snippets/$SITE.conf;

Then run:  sudo nginx -t && sudo systemctl reload nginx
and re-run: sudo bash deploy/setup.sh   (to check it)
EOF
    exit 0
  fi
  nginx -t || die "nginx rejected the configuration. See the error above."
  systemctl reload nginx
  # A reload is graceful: old nginx workers answer for a moment, so give it a few tries.
  ok=""
  for _ in $(seq 10); do
    if curl -fsS --max-time 15 --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN$PREFIX/ready" >/dev/null 2>&1; then ok=1; break; fi
    sleep 1
  done
  if [[ -n "$ok" ]]; then
    echo "https://$DOMAIN$PREFIX/ready answers."
  else
    warn "https://$DOMAIN$PREFIX/ready did not answer. Check that the include line is in the HTTPS (443) server block."
  fi
  say "Done"
  cat <<EOF
The Bite API ($DEPLOY_ENV) is running at https://$DOMAIN$PREFIX/  (model: BONC B&G AI; the rest of $DOMAIN is untouched)

  API docs:      https://$DOMAIN$PREFIX/docs   (Swagger UI; the spec is https://$DOMAIN$PREFIX/openapi.yaml)
  Create a Bite: POST https://$DOMAIN$PREFIX/v1/bite/summary
  Ready check:   curl -s https://$DOMAIN$PREFIX/ready
  Auth:          $( [[ -n "$TOKEN" ]] && echo "every /v1/bite call needs  Authorization: Bearer <SERVICE_TOKEN from deploy/.env>" || echo "none - the API is open to all (set SERVICE_TOKEN in deploy/.env to lock it)")

  Logs:          sudo docker compose -f $COMPOSE_REL logs -f bite-api
  Update:        sudo bash deploy/update.sh
EOF
  exit 0
fi

say "Adding the nginx site for $DOMAIN"
others="$(grep -lsE "(^|[[:space:];{])server_name[^;]*[[:space:]]${DOMAIN//./[.]}([[:space:]]|;)" \
  /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf 2>/dev/null | grep -v "/$SITE\$" || true)"
[[ -z "$others" ]] || die "$DOMAIN is already served by another nginx site: $(echo $others). Give the Bite API its own name (a new DNS A record) in DOMAIN."
conf="/etc/nginx/sites-available/$SITE"
if [[ -f "$conf" ]] && grep -q "ssl_certificate" "$conf"; then
  echo "Site already has HTTPS from an earlier run; leaving it as is."
else
  sed -e "s/__DOMAIN__/$DOMAIN/g" -e "s/__APP_PORT__/$APP_PORT/g" "$REPO_DIR/deploy/nginx-bonc-bite.conf" > "$conf"
fi
ln -sf "$conf" "/etc/nginx/sites-enabled/$SITE"
if ! nginx -t; then
  rm -f "/etc/nginx/sites-enabled/$SITE"
  die "nginx rejected the new site (other sites are untouched). See the error above."
fi
systemctl reload nginx

say "Getting the HTTPS certificate"
server_ip="$(hostname -I | awk '{print $1}')"
dns_ip="$(getent ahostsv4 "$DOMAIN" | awk 'NR==1 {print $1}')"
if [[ -z "$dns_ip" ]]; then
  die "$DOMAIN has no DNS A record yet. Point it at $server_ip, wait for DNS, then re-run this script."
elif [[ "$dns_ip" != "$server_ip" ]]; then
  warn "$DOMAIN points at $dns_ip, but this server's first address is $server_ip. If that's wrong, certbot will fail."
fi
if [[ -n "$EMAIL" ]]; then email_args=(-m "$EMAIL"); else
  email_args=(--register-unsafely-without-email)
  warn "No CERTBOT_EMAIL: no expiry notices will be sent. Renewal is still automatic."
fi
certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos "${email_args[@]}" --redirect --keep-until-expiring

if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  ufw allow 'Nginx Full' >/dev/null && echo "Firewall (ufw): allowed HTTP and HTTPS."
fi

say "Done"
cat <<EOF
The Bite API ($DEPLOY_ENV) is running at https://$DOMAIN  (model: BONC B&G AI - Ollama "$BITE_MODEL", built on $MODEL)

  API docs:      https://$DOMAIN/docs   (Swagger UI; the spec is https://$DOMAIN/openapi.yaml)
  Ready check:   curl -s https://$DOMAIN/ready
  Auth:          $( [[ -n "$TOKEN" ]] && echo "every /v1/bite call needs  Authorization: Bearer <SERVICE_TOKEN from deploy/.env>" || echo "none - the API is open to all (set SERVICE_TOKEN in deploy/.env to lock it)")

  Logs:          sudo docker compose -f $COMPOSE_REL logs -f bite-api
  Threads:       sudo bash deploy/bench.sh     (staging copy; then OLLAMA_NUM_THREAD in deploy/.env, sudo bash deploy/model.sh)
  Update:        sudo bash deploy/update.sh
EOF

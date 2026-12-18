#!/usr/bin/env bash
# Starts GlassBox in Docker: database, API, customer app (:3000) and ops app (:3001).
# The first run creates .env; later runs only add settings that are new. Existing lines are never changed.
#   ./start.sh          builds the images from this code
#   ./start.sh --pull   downloads the ready-made images from Docker Hub instead (no build)
set -euo pipefail
cd "$(dirname "$0")"

case "${1:-}" in
  "") mode=build ;;
  --pull) mode=pull ;;
  *) echo "Usage: ./start.sh [--pull]"; exit 1 ;;
esac

docker info >/dev/null 2>&1 || { echo "Docker isn't running. Open Docker Desktop, wait until it's ready, then try again."; exit 1; }

if [ ! -f .env ]; then
  (umask 077; cp .env.example .env)
  echo "Created .env from .env.example"
fi
[ -z "$(tail -c1 .env)" ] || echo >> .env  # make sure the last line is complete before adding to it
while IFS= read -r line; do
  grep -q "^${line%%=*}=" .env || { echo "$line" >> .env; echo "Added ${line%%=*} to .env"; }
done < <(grep -E '^[A-Z_]+=' .env.example)
# 1 was the only safe value while copilot reviews ran inside the API (until 17 Dec). The worker does them now.
if grep -q '^WEB_CONCURRENCY=1$' .env; then
  sed -i.bak 's/^WEB_CONCURRENCY=1$/WEB_CONCURRENCY=2/' .env && rm .env.bak
  echo "WEB_CONCURRENCY is now 2: the copilot runs on the worker"
fi
if grep -q '^GRAFANA_ADMIN_PASSWORD=$' .env; then
  sed -i.bak "s/^GRAFANA_ADMIN_PASSWORD=$/GRAFANA_ADMIN_PASSWORD=$(openssl rand -hex 12)/" .env && rm .env.bak
  echo "Made a Grafana admin password (only needed to change the dashboard)"
fi
if grep -q '^JWT_SECRET=$' .env; then
  secret=$(openssl rand -hex 32)
  sed -i.bak "s/^JWT_SECRET=$/JWT_SECRET=$secret/" .env && rm .env.bak
  echo "Made a new JWT_SECRET"
fi

# --pull: point Compose at the published images, once; later commands (down, logs, --scale) use them too
if [ "$mode" = pull ]; then
  grep -q '^API_IMAGE=' .env || { echo "API_IMAGE=aayushdevelops/glassbox-api:latest" >> .env; echo "Added API_IMAGE to .env"; }
  grep -q '^WEB_IMAGE=' .env || { echo "WEB_IMAGE=aayushdevelops/glassbox-web:latest" >> .env; echo "Added WEB_IMAGE to .env"; }
fi

# a GlassBox server started without Docker would keep the ports busy
for port in 8000 3000 3001; do
  for pid in $(lsof -tiTCP:$port -sTCP:LISTEN 2>/dev/null || true); do
    cmd=$(ps -o command= -p "$pid" || true)
    case "$cmd" in
      *backend.main*|*server.js*) echo "Stopping the old GlassBox server on :$port (pid $pid)"; kill "$pid" ;;
      *[Dd]ocker*|"") ;;  # ours from last time; Compose replaces it
      *) echo "Port $port is used by another program: $cmd"; exit 1 ;;
    esac
  done
done

if [ "$mode" = pull ]; then
  docker compose pull
  docker compose up --no-build --detach --wait
else
  docker compose up --build --detach --wait
fi

echo
echo "  Customer app   http://localhost:3000"
echo "  Ops app        http://localhost:3001"
echo "  Live database  http://localhost:8000/database"
echo "  Emails         http://localhost:8025   (Mailpit: every message the worker sends)"
echo "  API docs       http://localhost:8000/docs"
echo
echo "  Staff logins: aayush (ops lead, admin), aarushi (surveyor), avinash (view only). The password is SEED_USER_PASSWORD in .env."
echo "  Stop:  docker compose down        (your claims are kept)"
echo "  Logs:  docker compose logs -f api worker"
echo "  More workers:  docker compose up -d --scale worker=3"

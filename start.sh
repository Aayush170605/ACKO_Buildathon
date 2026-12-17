#!/usr/bin/env bash
# Starts ClaimDesk in Docker: database, API, customer app (:3000) and ops app (:3001).
# The first run creates .env; later runs only add settings that are new. Existing lines are never changed.
set -euo pipefail
cd "$(dirname "$0")"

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
if grep -q '^JWT_SECRET=$' .env; then
  secret=$(openssl rand -hex 32)
  sed -i.bak "s/^JWT_SECRET=$/JWT_SECRET=$secret/" .env && rm .env.bak
  echo "Made a new JWT_SECRET"
fi

# a ClaimDesk server started without Docker would keep the ports busy
for port in 8000 3000 3001; do
  for pid in $(lsof -tiTCP:$port -sTCP:LISTEN 2>/dev/null || true); do
    cmd=$(ps -o command= -p "$pid" || true)
    case "$cmd" in
      *backend.main*|*server.js*) echo "Stopping the old ClaimDesk server on :$port (pid $pid)"; kill "$pid" ;;
      *[Dd]ocker*|"") ;;  # ours from last time; Compose replaces it
      *) echo "Port $port is used by another program: $cmd"; exit 1 ;;
    esac
  done
done

docker compose up --build --detach --wait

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

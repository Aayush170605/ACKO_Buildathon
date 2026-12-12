#!/usr/bin/env bash
# Start ClaimDesk: backend (:8000), customer app (:3000), ops app (:3001).
# Any old ClaimDesk server still holding one of those ports is stopped first, so you
# never end up talking to stale code. Ctrl+C stops all three.
cd "$(dirname "$0")"

for port in 8000 3000 3001; do
  for pid in $(lsof -tiTCP:$port -sTCP:LISTEN 2>/dev/null); do
    cmd=$(ps -o command= -p "$pid")
    if [[ "$cmd" == *"backend.main"* || "$cmd" == *"server.js"* ]]; then
      echo "Stopping old ClaimDesk server on :$port (pid $pid)"
      kill "$pid"
    else
      echo "Port $port is used by another program: $cmd"; exit 1
    fi
  done
done
sleep 1

./venv/bin/uvicorn backend.main:app --port 8000 &
node customer-app/server.js &
node ops-app/server.js &
trap 'kill $(jobs -p) 2>/dev/null' EXIT INT TERM

sleep 2
echo
echo "  Customer app   http://localhost:3000"
echo "  Ops app        http://localhost:3001"
echo "  Live database  http://localhost:8000/database  (also /database on :3000 and :3001)"
echo "  API docs       http://localhost:8000/docs"
echo
wait

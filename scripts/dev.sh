#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
backend=$root/backend
if [[ -f .env && "${1:-}" != "--configured" ]]; then
  exec "$backend/.venv/bin/dotenv" -f "$root/.env" run --no-override -- bash "$root/scripts/dev.sh" --configured
fi
export API_TARGET="http://127.0.0.1:${API_PORT:-8000}"
pids=()
stop_services(){
  trap - INT TERM EXIT
  for pid in "${pids[@]}"; do kill -TERM "$pid" 2>/dev/null || true; done
  wait || true
}
trap stop_services EXIT
trap 'exit 130' INT TERM
cd "$backend"
if [[ -z "${REDIS_URL:-}" ]]; then
  export REDIS_URL=redis://127.0.0.1:16379/0
  mkdir -p .local-redis
  redis-server --port 16379 --bind 127.0.0.1 --dir "$backend/.local-redis" --appendonly yes &
  pids+=("$!")
  sleep 1
  kill -0 "$!" || { echo 'Choose a dedicated REDIS_URL or free port 16379.' >&2; exit 1; }
fi
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.api.main:app --no-access-log --port "${API_PORT:-8000}" &
pids+=("$!")
.venv/bin/celery -A app.core.config:queue worker --pool=prefork --concurrency="${WORKERS:-3}" &
pids+=("$!")
.venv/bin/celery -A app.core.config:queue beat &
pids+=("$!")
cd "$root/frontend"
node node_modules/vite/bin/vite.js --port "${WEB_PORT:-5173}" --strictPort --bypass-lock &
pids+=("$!")
while sleep 2; do
  for pid in "${pids[@]}"; do kill -0 "$pid" || exit 1; done
done

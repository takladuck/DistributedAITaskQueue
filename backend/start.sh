#!/bin/bash
set -eu

if [[ -n "${DOPPLER_TOKEN:-}" && "${1:-}" != "--configured" ]]; then
  exec doppler run -- ./start.sh --configured
fi

python -m app.worker &
worker=$!
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" &
api=$!

stop_children() {
  kill -TERM "$worker" "$api" 2>/dev/null || true
  wait "$worker" || true
  wait "$api" || true
}
trap 'stop_children; exit 0' TERM INT
# Exit if either process dies so the hosting service can restart the pair.
status=0
wait -n || status=$?
stop_children
exit "$status"

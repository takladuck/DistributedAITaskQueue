#!/bin/bash
set -e

echo "Starting Distributed AI Task Queue..."

if [ -n "$DOPPLER_TOKEN" ]; then
  echo "DOPPLER_TOKEN detected; injecting secrets via Doppler..."
  RUN_PREFIX="doppler run --"
else
  echo "No DOPPLER_TOKEN set; using container environment variables..."
  RUN_PREFIX=""
fi

echo "Starting background worker... (Logs redirected to /tmp/worker.log)"
$RUN_PREFIX python -m app.worker > /tmp/worker.log 2>&1 &

echo "Starting FastAPI server..."
exec $RUN_PREFIX uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"

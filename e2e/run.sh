#!/usr/bin/env bash
# The end-to-end test: start the compose stack (docker-compose.yml with
# e2e/compose.yml over it), run the smoke checks (e2e/smoke.py), and take the
# stack down with its volumes whatever happened, printing every service's log
# first when anything failed.
#
#   make e2e    (builds the image from the checkout, then runs this)
#
# The image is the one e2e/e2e.env names; this script never builds or pulls
# it. The project name keeps the stack apart
# from any other compose project on the machine (E2E_PROJECT changes it).
set -euo pipefail
cd "$(dirname "$0")/.."

project=${E2E_PROJECT:-jobscripts-e2e}
env_file=$(mktemp)
compose=(docker compose -p "$project" --env-file "$env_file" -f docker-compose.yml -f e2e/compose.yml)

finish() {
  local status=$?
  if [ "$status" -ne 0 ]; then
    echo "e2e failed (exit $status); the stack as it stood:" >&2
    "${compose[@]}" ps -a >&2 || true
    "${compose[@]}" logs --no-color --timestamps >&2 || true
  fi
  "${compose[@]}" down -v --remove-orphans || true
  rm -f "$env_file"
  exit "$status"
}
trap finish EXIT

# The required secrets, made the way example.env says to make them.
service_token=$(openssl rand -hex 32)
{
  cat e2e/e2e.env
  echo "APP_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')"
  echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
  echo "JOBTRACKER_SERVICE_TOKEN=$service_token"
  echo "OPENAI_API_KEY=e2e-$(openssl rand -hex 8)"
} >"$env_file"
api_address=$(sed -n 's/^API_PORT=//p' e2e/e2e.env)

"${compose[@]}" up -d --wait --wait-timeout 600

echo "- the worker reaches the model provider it was given"
"${compose[@]}" exec -T worker python -c \
  "import os, urllib.request; urllib.request.urlopen(os.environ['OPENAI_BASE_URL'] + '/models', timeout=10)"

E2E_API="http://$api_address" E2E_SERVICE_TOKEN="$service_token" python3 e2e/smoke.py

echo "- the api and the worker are still healthy after the smoke"
for service in api worker; do
  container=$("${compose[@]}" ps -q "$service")
  health=$(docker inspect -f '{{.State.Health.Status}}' "$container")
  [ "$health" = healthy ] || { echo "$service is $health" >&2; exit 1; }
done

echo "- model calls the stack made: $("${compose[@]}" exec -T model python -c \
  "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/calls').read().decode())")"
echo "e2e passed"

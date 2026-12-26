#!/bin/sh
# Rebuild and restart the compose stack on the box for one tested commit.
# Run as root by SSM Run Command (scripts/ci-deploy.sh), in the clone, after
# those commands took the deploy lock and fast-forwarded to <sha>.
# plans/ci-cd.md, Design 2, has the why for each step.
#
# Its output lands in the GitHub Actions log: never trace, and never print
# compose config or container logs (both can show values from env files).
#
# No key and no AWS call: the backend's LLM needs none. Its URL comes from the
# root env file next to the compose files, which compose reads by itself
# (docker-compose.prod.yml); this script never reads, writes or prints it.
# A changed URL changes the backend's config, so `up -d` recreates it.
# plans/llm-tailscale.md.
set -eu

sha="${1:-}"
case "$sha" in
  "" | *[!0-9a-f]*) echo "deploy: usage: deploy.sh <40-hex sha>"; exit 2 ;;
esac
if [ "${#sha}" -ne 40 ]; then
  echo "deploy: usage: deploy.sh <40-hex sha>"
  exit 2
fi

# git runs as the clone's owner, so root never takes over its files and git's
# ownership check does not refuse the repo. Docker runs as root.
if [ "$(id -u)" -eq 0 ]; then
  owner=$(stat -c %U .)
  as_owner() { sudo -u "$owner" -H "$@"; }
else
  as_owner() { "$@"; }
fi

fail() {
  echo "deploy: $1 failed"
  docker compose ps || true
  exit 1
}

# 1. The merge must have landed exactly the tested commit.
head=$(as_owner git rev-parse HEAD)
if [ "$head" != "$sha" ]; then
  echo "deploy: HEAD is $head, expected $sha"
  exit 2
fi

# 2. Every compose call below uses the production override.
export COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml

# 3. Build first: a failed build changes nothing that is running.
echo "deploy: building images"
docker compose build

# 4. Make sure the database runs, without swapping the one the old backend
#    is using. The image only applies schema.sql to an empty volume.
echo "deploy: waiting for the database"
docker compose up -d --no-recreate db
tries=0
until docker compose exec -T db pg_isready -U phonetic -d phonetic_chess >/dev/null; do
  tries=$((tries + 1))
  if [ "$tries" -ge 30 ]; then
    echo "deploy: database not ready after 30 tries"
    exit 1
  fi
  sleep 2
done

# 5. schema.sql only adds, and is safe to re-run on live data.
echo "deploy: applying backend/schema.sql"
docker compose exec -T db psql -U phonetic -d phonetic_chess \
  -v ON_ERROR_STOP=1 -q -f - < backend/schema.sql

# 6. Swap in the new containers.
echo "deploy: starting containers"
docker compose up -d || fail "docker compose up"

# 7. A 404 for a game that does not exist means nginx, the backend and a
#    database query all answered. 502: no backend. 500: the query failed.
tries=0
while :; do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
    http://127.0.0.1:8080/api/sessions/deploy-healthcheck || true)
  if [ "$code" = "404" ]; then
    break
  fi
  tries=$((tries + 1))
  if [ "$tries" -ge 30 ]; then
    fail "health check"
  fi
  sleep 2
done

echo "deploy: $sha is live"

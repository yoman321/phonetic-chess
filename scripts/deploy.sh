#!/bin/sh
# Rebuild and restart the compose stack on the box for one tested commit.
# Run as root by SSM Run Command (scripts/ci-deploy.sh), in the clone, after
# those commands took the deploy lock and fast-forwarded to <sha>.
# plans/ci-cd.md, Design 2, has the why for each step.
#
# Its output lands in the GitHub Actions log: never trace, and never print
# compose config or container logs (both can show values from env files).
#
# GROQ_API_KEY comes from Parameter Store into a root-only file on tmpfs, and
# the backend reads it from there (docker-compose.prod.yml). The value never
# enters a shell variable or this script's output. plans/param-store-secrets.md.
# The backend reads the key only at import, so new key bytes force a recreate
# of backend and frontend (plans/key-change-restart.md).
set -eu

sha="${1:-}"
case "$sha" in
  "" | *[!0-9a-f]*) echo "deploy: usage: deploy.sh <40-hex sha>"; exit 2 ;;
esac
if [ "${#sha}" -ne 40 ]; then
  echo "deploy: usage: deploy.sh <40-hex sha>"
  exit 2
fi

# The region goes into the aws command line. The case drops any character,
# newlines included, that grep -x would let through on a second line.
region="${AWS_REGION:-}"
case "$region" in
  "" | *[!a-z0-9-]*) echo "deploy: AWS_REGION must be a region like us-east-1"; exit 2 ;;
esac
if ! printf '%s\n' "$region" | grep -Eqx '[a-z]{2}(-[a-z]+)+-[0-9]+'; then
  echo "deploy: AWS_REGION must be a region like us-east-1"
  exit 2
fi
secret_dir="${DEPLOY_SECRET_DIR:-/run/phonetic-chess}"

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

# 2. Read the key before any compose call: a failure changes nothing running,
#    and every compose call below can resolve the production override.
#    The old key file stays as it was until the new one is complete.
echo "deploy: reading GROQ_API_KEY from Parameter Store"
parent=$(dirname "$secret_dir")
fs=$(stat -f -c %T "$parent" 2>/dev/null || true)
if [ "$fs" != "tmpfs" ]; then
  echo "deploy: $parent is not tmpfs (${fs:-unknown}); the key must stay off disk"
  exit 1
fi
old_umask=$(umask)
umask 077
mkdir -p "$secret_dir"
chmod 700 "$secret_dir"
new_key="$secret_dir/groq_api_key.new"
aws_err="$secret_dir/aws-error"
trap 'rm -f "$new_key" "$aws_err"' EXIT
if ! AWS_PAGER= aws ssm get-parameter --name /phonetic-chess/GROQ_API_KEY \
  --with-decryption --query Parameter.Value --output text \
  --region "$region" > "$new_key" 2> "$aws_err"; then
  # Raw AWS errors can echo request details: print only the error code.
  code=$(sed -n 's/.*An error occurred (\([A-Za-z]*\)).*/\1/p' "$aws_err" | head -n 1)
  echo "deploy: reading GROQ_API_KEY from Parameter Store failed (${code:-no AWS error code})"
  exit 1
fi
if ! grep -q '[^[:space:]]' "$new_key"; then
  echo "deploy: GROQ_API_KEY in Parameter Store is empty"
  exit 1
fi
# New bytes (or no old file) mark a recreate for step 6. cmp -s prints
# nothing. The empty marker survives a failed run, so a later run that finds
# the same bytes still recreates.
pending="$secret_dir/recreate-pending"
if ! cmp -s "$new_key" "$secret_dir/groq_api_key"; then
  : > "$pending"
fi
# Atomic: a running backend keeps the old file until it is recreated.
mv -f "$new_key" "$secret_dir/groq_api_key"
umask "$old_umask"
export GROQ_SECRET_FILE="$secret_dir/groq_api_key"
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
# A new key reaches the backend only in a new container. nginx looks up the
# backend's address once at start, so the frontend is recreated with it.
# --no-deps: never touch db.
if [ -e "$pending" ]; then
  echo "deploy: the key changed, recreating backend and frontend"
  docker compose up -d --no-deps --force-recreate backend frontend \
    || fail "backend recreate"
  rm -f "$pending"
fi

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

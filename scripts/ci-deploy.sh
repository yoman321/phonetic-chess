#!/bin/sh
# Runs on the GitHub runner, deploy job of .github/workflows/ci.yml.
# Trades GitHub's OIDC token for the AWS role, sends one SSM Run Command to
# the one instance, and waits for it. plans/ci-cd.md, Design 2.
#
# The OIDC token only ever sits in a 0600 file under RUNNER_TEMP: never in a
# shell variable, never on output. Never trace this script.
set -eu

# Each input reaches a root shell on the box, so each must match exactly.
valid() {
  python3 -c 'import re, sys; sys.exit(0 if re.fullmatch(sys.argv[2], sys.argv[1]) else 1)' \
    "$2" "$3" || { echo "ci-deploy: $1 is missing or not valid"; exit 2; }
}
valid AWS_ROLE_ARN "${AWS_ROLE_ARN:-}" 'arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]+'
valid AWS_REGION "${AWS_REGION:-}" '[a-z]{2}(-[a-z]+)+-[0-9]+'
valid EC2_INSTANCE_ID "${EC2_INSTANCE_ID:-}" 'i-[0-9a-f]{8,17}'
valid DEPLOY_DIR "${DEPLOY_DIR:-}" '/[A-Za-z0-9._/-]+'
valid GITHUB_SHA "${GITHUB_SHA:-}" '[0-9a-f]{40}'
if [ -z "${RUNNER_TEMP:-}" ] || [ -z "${ACTIONS_ID_TOKEN_REQUEST_URL:-}" ] \
  || [ -z "${ACTIONS_ID_TOKEN_REQUEST_TOKEN:-}" ]; then
  echo "ci-deploy: needs RUNNER_TEMP and the job permission id-token: write"
  exit 2
fi

umask 077
token_file="$RUNNER_TEMP/oidc-token"
params_file="$RUNNER_TEMP/ssm-params.json"
inv_file="$RUNNER_TEMP/ssm-invocation.json"
err_file="$RUNNER_TEMP/ssm-error.txt"
trap 'rm -f "$token_file" "$params_file" "$inv_file" "$err_file"' EXIT

# GitHub's OIDC token for AWS STS. The response's token field is "value"
# (actions/toolkit, packages/core/src/oidc-utils.ts).
curl -sSf -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
  "$ACTIONS_ID_TOKEN_REQUEST_URL&audience=sts.amazonaws.com" \
  | python3 -c 'import json, sys; open(sys.argv[1], "w").write(json.load(sys.stdin)["value"])' \
    "$token_file"

# The AWS CLI assumes the role itself from these.
export AWS_WEB_IDENTITY_TOKEN_FILE="$token_file"
export AWS_ROLE_SESSION_NAME="gh-deploy-${GITHUB_RUN_ID:-0}"
export AWS_ROLE_ARN AWS_REGION

# Fetch and merge are sent from this tested commit, so the deploy.sh that runs
# on the box is always the one just merged. The fd-9 lock frees itself when
# the last process holding it dies, even after a kill.
# deploy.sh needs the region to read the Groq key from Parameter Store; the
# box has no region of its own configured. Already checked by valid above.
python3 - "$params_file" "$DEPLOY_DIR" "$GITHUB_SHA" "$AWS_REGION" <<'PY'
import json
import sys

path, box_dir, sha, region = sys.argv[1:5]
commands = [
    "set -eu",
    "exec 9>/run/lock/phonetic-chess-deploy.lock",
    "flock -n 9 || { echo 'deploy: another deploy is running'; exit 1; }",
    f"cd '{box_dir}'",
    "o=$(stat -c %U .)",
    'sudo -u "$o" -H git fetch origin main',
    f'sudo -u "$o" -H git merge --ff-only {sha}',
    f"AWS_REGION='{region}' sh scripts/deploy.sh {sha}",
]
with open(path, "w") as f:
    # executionTimeout stays under the 180 x 10 s poll window, so a deploy
    # never outlives the job that waits for it.
    json.dump({"executionTimeout": ["1500"], "commands": commands}, f)
PY

command_id=$(aws ssm send-command \
  --instance-ids "$EC2_INSTANCE_ID" \
  --document-name AWS-RunShellScript \
  --comment "deploy $GITHUB_SHA" \
  --parameters "file://$params_file" \
  --timeout-seconds 120 \
  --query Command.CommandId --output text)
echo "ci-deploy: sent command $command_id to $EC2_INSTANCE_ID"

# Run Command is eventually consistent: right after send-command the
# invocation may not exist yet. That counts as pending.
polls=0
while [ "$polls" -lt 180 ]; do
  polls=$((polls + 1))
  if aws ssm get-command-invocation --command-id "$command_id" \
    --instance-id "$EC2_INSTANCE_ID" --output json >"$inv_file" 2>"$err_file"; then
    status=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["Status"])' "$inv_file")
  elif grep -q InvocationDoesNotExist "$err_file"; then
    status=Pending
  else
    echo "ci-deploy: could not read the command's status:"
    head -c 2000 "$err_file"
    exit 1
  fi

  case "$status" in
    Pending | InProgress | Delayed | Cancelling)
      sleep 10
      ;;
    Success | Cancelled | TimedOut | Failed)
      python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
print("--- box output ---")
print(d.get("StandardOutputContent", ""))
print("--- box errors ---")
print(d.get("StandardErrorContent", ""))' "$inv_file"
      if [ "$status" = "Success" ]; then
        echo "ci-deploy: deployed $GITHUB_SHA"
        exit 0
      fi
      echo "ci-deploy: deploy ended $status"
      exit 1
      ;;
    *)
      echo "ci-deploy: unknown status $status"
      exit 1
      ;;
  esac
done

echo "ci-deploy: still running after 180 polls, gave up"
exit 1

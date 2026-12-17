# Groq key from SSM Parameter Store, never plain text on the box

_Status: frozen 2026-12-16._ Asked by the user, 2026-12-16: "I want also to move the secrets to github (ci/cd) pipeline, so it's nost just plain text in the ec2 box". Told that SSM Run Command would keep the key in AWS's command history, and offered Parameter Store (SecureString) read by the box's instance role, the user said: "ok then use the recommend aws secret store".

## User answers

2026-12-16, "ok then use the recommend aws secret store": approves this security change and the rewrite of the `docs/project.md` invariant that begins "CI and deploy hold no secrets". GitHub, the workflow and `ci-deploy.sh` still hold none; only `deploy.sh` on the box reads the one secret, with the instance role.

2026-12-16, Open question 1: told that `AmazonSSMManagedInstanceCore` lets the box read every parameter in the account, and recommended leaving it as is, the user said "Yes, go on". Option (a): accept; keep the one-ARN inline allow as written intent.

## Goal

1. `GROQ_API_KEY` is plain text in the box's `backend/.env`, and `env_file` copies it into Docker's on-disk container config. A snapshot or stray read leaks a paid key.
2. The key must reach the backend with no secret in GitHub, no long-lived AWS key, nothing in the public Actions log.
3. Local dev and tests must not change.

**Done when:** a deploy reads the key from Parameter Store into a 0600 file on tmpfs, the backend reads that file, the key is in 0 bytes of deploy output; a failed or empty read stops the deploy before any `docker compose` call; with no key file configured, `backend/.env` works as today; G1-G4 and Verify pass; README has setup and migration steps.

## Design

### 1. Where the key lives

SecureString `/phonetic-chess/GROQ_API_KEY`, Standard tier, key `alias/aws/ssm`, created by the user in the console (no shell history). The name is a constant in `deploy.sh`, not an input. Instance role `phonetic-chess-ec2-ssm` gets an inline `ssm:GetParameter` on `arn:aws:ssm:REGION:ACCOUNT_ID:parameter/phonetic-chess/GROQ_API_KEY`; no `kms:Decrypt` (A2). See Open question 1.

### 2. `scripts/deploy.sh`

- With the sha check: `AWS_REGION` must match `[a-z]{2}(-[a-z]+)+-[0-9]+` (`grep -Eqx`), else exit 2 before any call. `secret_dir="${DEPLOY_SECRET_DIR:-/run/phonetic-chess}"` (override for tests).
- New step after the `HEAD` check, before `docker compose build`: a failure changes nothing running, and every compose call can resolve the override.
  - `stat -f -c %T` of `secret_dir`'s parent must print `tmpfs`, else exit 1 before `aws`. Enforces "never on disk".
  - Save `umask`, then `umask 077`; `mkdir -p "$secret_dir"`, then `chmod 700 "$secret_dir"` (a dir left from before keeps no looser mode). `AWS_PAGER= aws ssm get-parameter --name /phonetic-chess/GROQ_API_KEY --with-decryption --query Parameter.Value --output text --region "$AWS_REGION"`, stdout to `groq_api_key.new`, stderr to `aws-error`, both in `secret_dir`. The value never enters a shell variable or output.
  - Non-zero exit: print only `deploy: reading GROQ_API_KEY from Parameter Store failed (<code>)`, `<code>` the letters-only name from `An error occurred (<code>)` (`sed`), or `no AWS error code`. Never raw stderr. Exit 1.
  - No non-space byte in the new file → `deploy: GROQ_API_KEY in Parameter Store is empty`, exit 1.
  - Else `mv -f` it over `groq_api_key` (atomic; the running backend keeps its inode), then restore the saved umask, so later steps run as before. `trap ... EXIT` removes `.new` and `aws-error`, so a failure leaves the old key file as it was.
  - `export GROQ_SECRET_FILE=<secret_dir>/groq_api_key COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml`. Later compose calls keep their argv.
- Non-comment lines must not contain `fetch` or `merge` (existing scan): say "reading".

### 3. `docker-compose.prod.yml`, production only

```yaml
services:
  backend:
    environment:
      GROQ_API_KEY_FILE: /run/secrets/groq_api_key
    secrets:
      - groq_api_key
secrets:
  groq_api_key:
    file: ${GROQ_SECRET_FILE:?deploy.sh sets GROQ_SECRET_FILE}
```

A `file:` secret is a single-file bind mount at `/run/secrets/<name>` (Docker docs, checked 2026-12-16; `file:` and the target default also in the compose-spec schema inside local Compose v5.1.3). The backend runs as root (no `USER` in `backend/Dockerfile`), so it reads the 0600 file; Docker's config records the path, not the value. `:?` fails any compose call with the variable unset (the local binary has "required variable %s is missing a value"). `docker-compose.yml` unchanged. No `uid`/`gid`/`mode`, no `env_file` `required:` (unconfirmed).

### 4. `backend/controller_operations/llm.py`

`GROQ_API_KEY = _read_groq_key()`, still at import. `GROQ_API_KEY_FILE` set → the file's text, stripped (the CLI adds `\n`); missing, unreadable or empty → `RuntimeError("GROQ_API_KEY_FILE is set but <path> is missing or empty")` `from None`, so gunicorn fails, the health check fails, the deploy goes red. A silent empty key would make every AI move a fallback. Not set → `os.environ.get("GROQ_API_KEY", "")`, as today. So in production the file beats a leftover `.env` value. Only the override sets `GROQ_API_KEY_FILE`: no default path, local dev and tests unchanged.

### 5. `scripts/ci-deploy.sh`

The box has no configured region; the CLI's IMDS region lookup is unverified. SSM line 8 becomes `AWS_REGION='<region>' sh scripts/deploy.sh <sha>`, already validated by `valid`. Nothing else; `ci.yml` unchanged.

### 6. Reboot

`/run` is cleared. Services have no `restart:`, so nothing starts on boot, as today. README: re-run the deploy job of the latest `ci` run on `main` (an older run fails the `HEAD` check). Never a bare `docker compose up -d`: without the override, the backend has no key once `.env` drops it.

### 7. Docs

- README, Production Deployment, in order: (a) box checks: `aws --version` (v2), `stat -f -c %T /run` → `tmpfs`, `swapon --show` empty, `/etc/os-release`, `docker compose version`; `aws --version` runs through Systems Manager → Run Command, `AWS-RunShellScript`, on the instance (same user and PATH as the deploy), the rest in any shell; (b) create the parameter; (c) inline policy JSON, placeholders; (d) through the same Run Command, `aws ssm get-parameter --name /phonetic-chess/GROQ_API_KEY --with-decryption --region REGION --query Parameter.Name --output text` prints the name, not the value; an `AccessDeniedException` naming KMS means A2 is wrong; (e) merge, deploy green, play one AI move; on the box, with `C=$(sudo docker compose ps -q backend)`: `sudo docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' $C | grep -cx 'GROQ_API_KEY_FILE=/run/secrets/groq_api_key'` prints `1`, and `sudo docker inspect --format '{{range .Mounts}}{{println .Destination}}{{end}}' $C | grep -cx /run/secrets/groq_api_key` prints `1` (counts only, never values); (f) only then delete the `GROQ_API_KEY=` line from the box's `backend/.env` (keep the file), re-run the deploy, and check `sudo docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' $(sudo docker compose ps -q backend) | grep -c '^GROQ_API_KEY='` prints `0`. Plus Design 6, and: a new parameter value reaches the backend only when its container is recreated.
- README Environment Variables and `docs/architecture.md` Configuration: `GROQ_API_KEY_FILE`, precedence.
- `docs/project.md`: the invariant below; Stack → Infra; Paid calls (Standard parameters are free).

## Invariants this keeps

- Rewritten (approved 2026-12-16, quoted above): "GitHub, the CI workflow and `ci-deploy.sh` hold no secrets and no long-lived AWS keys. CI's AWS access is an OIDC role that trusts only pushes to `main` of this repo and may only send SSM Run Command to the one instance. The box's AWS access is its instance role only. `deploy.sh` reads `GROQ_API_KEY` from Parameter Store into a 0600 root-only file on tmpfs and never prints it. The deploy never reads, prints or changes `backend/.env`, never prints environment, compose config or container logs, and is off until `DEPLOY_ENABLED` is `true`. At most one deploy runs on the box at a time. Every action in the workflow is pinned to a full commit SHA."
- Secrets never logged or returned; the frontend is untouched.
- Ports, one gunicorn worker, `schema.sql`: untouched. Tests reach no AWS, Docker or database.

## Gates

All fast tier, `backend/tests/`.

**G1 `test_deploy_script.py`.** Existing cases move to the new spec: an `aws` stub prints `gsk_PSTORE_SENTINEL`; env `AWS_REGION=us-east-1`, `DEPLOY_SECRET_DIR=<tmp>/run/phonetic-chess`; the `stat` stub branches on its first argument: `-f` prints `${FS_TYPE:-tmpfs}`, anything else prints `ec2-user` as today; `HAPPY_ORDER`, `STEPS` gain the `aws` line second, and `_steps` gains the `"aws "` prefix; the `docker` stub appends `$COMPOSE_FILE|$GROQ_SECRET_FILE|<file exists>` to `$STUB_STATE/compose-env`, not `STUB_LOG`, one line per call. New: (a) happy: 1 `aws` call, argv exactly `ssm get-parameter --name /phonetic-chess/GROQ_API_KEY --with-decryption --query Parameter.Value --output text --region us-east-1`; key file mode `0o600`, dir `0o700`, stripped content equals the sentinel, 1 dir entry; `compose-env` has one line per `docker` call, each `docker-compose.yml:docker-compose.prod.yml|<key file>|yes`. (b) Pre-made dir at `0o755` with an old key file at `0o644` → dir `0o700`, file `0o600`, new content. (c) `aws` prints the sentinel on stdout and stderr with `An error occurred (AccessDeniedException)`, exits 254 → exit 1, `AccessDeniedException` on stdout, 0 docker calls, old file bytes unchanged, 1 dir entry. (d) `aws` prints `\n` → exit 1, 0 docker calls, old file unchanged. (e) `FS_TYPE=xfs` → exit 1, 0 `aws`, 0 docker, no dir. (f) `AWS_REGION` unset, or `us-east-1; id` → exit 2, 0 calls. (g) Every case: both sentinels in 0 bytes of stdout and stderr; script text: 0 lines with both `$(` and `get-parameter`, 0 `cat` of `groq_api_key`.

**G2 `test_ci_deploy_script.py`.** Line 8 is `AWS_REGION='us-east-1' sh scripts/deploy.sh <sha>`; the logging `deploy.sh` stub adds `region=$AWS_REGION`; the box test asserts `deploy.sh <sha> region=us-east-1`.

**G3 `test_groq_key_file.py`.** Each case imports `controller_operations.llm` in a subprocess (`cwd=backend`, minimal env), printing only booleans. (a) File `FILE_SENTINEL\n` + env `ENV_SENTINEL` → `llm._client.api_key == "FILE_SENTINEL"` and `llm.GROQ_API_KEY` too. (b) Path missing → exit ≠ 0, stderr has `GROQ_API_KEY_FILE`, `ENV_SENTINEL` in 0 bytes. (c) File `" \n"` → as (b). Regression, pass before: R1 no file var, env set → `"ENV_SENTINEL"`; R2 neither → `""`.

**G4 same file, compose text.** `docker-compose.prod.yml` counts: `GROQ_API_KEY_FILE: /run/secrets/groq_api_key` 1, `file: ${GROQ_SECRET_FILE:?` 1, `GROQ_API_KEY:` 0, `env_file` 0. `docker-compose.yml`: `secrets:` 0, `GROQ_API_KEY_FILE` 0. G1(a) already proves both exports reach every compose call.

**C1, merge check before merge (main session, local Compose, no pytest: tests reach no Docker).** First read `docker compose config --help` for a validate-only flag that prints nothing; if none exists, skip C1 and log it. With it: `-f docker-compose.yml -f docker-compose.prod.yml config <flag>` exits 0 with `GROQ_SECRET_FILE` set to an empty scratch file, and exits ≠ 0 with output naming `GROQ_SECRET_FILE` when unset. Never run `config` without that flag: it would print `backend/.env` values. The mount itself is checked live by README (e).

## Assumptions

- A1. Box: Amazon Linux 2023, AWS CLI v2, `/run` on tmpfs, no swap (swap could page tmpfs to disk). README (a) checks.
- A2. No `kms:Decrypt` grant for `alias/aws/ssm`: AWS docs (checked 2026-12-16) say "All users within the customer account have access to the default AWS managed key", with no policy settable on it.
- A3. The ARN of a `/`-prefixed name has one slash after `parameter`. Checked 2026-12-16: the Parameter Store access page's examples are `arn:aws:ssm:us-east-1:111122223333:parameter/prod-*` (name right after one slash); the leading-slash case is not shown verbatim. README (d)'s read check, run with the policy in place, confirms it live.
- A4. `COMPOSE_FILE` is `:`-separated on Linux. Checked 2026-12-16: Compose's environment-variables page, "Mac and Linux: `:` (colon)".
- A5. Compose recreates `backend` when its env or secrets config changes. README (f) checks.
- A6. Standard parameters cost nothing (AWS pricing, checked 2026-12-16).
- A7. `--query Parameter.Value --output text` prints the raw value plus `\n`. Checked 2026-12-16: the CLI output-format page shows unquoted values on tab-delimited lines; the trailing `\n` is implied, not stated. The backend strips either way.

## Open questions

1. **Resolved 2026-12-16: option (a), see User answers.** `AmazonSSMManagedInstanceCore` (checked on AWS's managed-policy reference, v2) allows `ssm:GetParameter` and `ssm:GetParameters` on `"*"`. Original question: `AmazonSSMManagedInstanceCore`, already attached, likely allows `ssm:GetParameter(s)` on `*` (confirm on AWS's managed-policy reference). Then the one-ARN allow narrows nothing: the box can read any parameter in the account (today only this one). Options: (a) accept (root on the box can read the key file anyway); (b) explicit `Deny` `ssm:GetParameter*` with `NotResource` the one ARN (may break SSM features); (c) a hand-kept copy of the managed policy without them. Plan builds (a) plus the inline allow unless the user picks another; the code is the same either way.

## Out of scope

Key rotation and a forced backend recreate; restart policies with a boot-time key read; the fixed DB password; other secrets. Found while reading, unverified: `application.py` imports `llm` (via `controller.sessions`) before `load_dotenv()`, so `python application.py` may see an empty key. Main session adds these to `BACKLOG.md`.

## Order of work

1. Done 2026-12-16: A3, A4, A7 and Open question 1 checked (see Assumptions, User answers).
2. G1-G4, existing cases moved; see each new gate fail for missing behavior (R1, R2 pass); commit alone.
3. `llm.py`. 4. `deploy.sh`, `docker-compose.prod.yml`, `ci-deploy.sh`; run C1. 5. README, `docs/architecture.md`, `docs/project.md`, BACKLOG.
6. Verify; push; open the pull request. The user does README (a)-(d) before merging, (e)-(f) after.

## Review

1. **medium**, Gates G4 / Done-when: the invariant "key is never in Docker's on-disk config, the backend reads it from the secret file" has no gate before merge. G4 only counts text in two YAML files; the merge, the `:?` guard and the mount are checked only by the first live deploy, after the real deploy has run. Fix: add to G4 a text check that `deploy.sh` exports `COMPOSE_FILE` listing both files and `GROQ_SECRET_FILE` before its first `docker compose` line (line-order scan), and add to README (e) a check that the backend's `.Config.Env` has `GROQ_API_KEY_FILE` and a `/run/secrets/groq_api_key` mount.
2. **low**, Design 2 / G1 stubs: existing `stat` stub prints `ec2-user` for every call. `deploy.sh` also calls `stat -c %U .` as root. Plan says only "`stat -f` prints `${FS_TYPE:-tmpfs}`". Fix: say the stub branches on `-f`, and keeps `ec2-user` otherwise.
3. **low**, G1: "the `docker` stub records `$COMPOSE_FILE|...`" does not say where. If it goes to `STUB_LOG`, it breaks `_steps` equality with `HAPPY_ORDER`. Fix: write it to a separate file under `STUB_STATE`; also add `"aws "` to the prefixes in `_steps`.
4. **low**, Design 2: `umask 077` set for the rest of the script also covers later compose steps. Fix: set it in a subshell around the key write, or restore it after the `mv`.
5. **low**, Design 2 / G1(b): a pre-existing `secret_dir` keeps its old mode. Only the file mode is gated. Fix: `chmod 700 "$secret_dir"` after `mkdir -p`, and assert `0o700` on a pre-made 0755 dir in (b).
6. **low**, Assumption A1 / README (a): `aws --version` is checked in a login shell, but the deploy runs under SSM Run Command as root with a narrower PATH. A missing `aws` there only shows on the first deploy. Fix: run the (a) and (d) checks through an SSM Run Command (or `sudo -i env -i`-style PATH), not an interactive shell.

## Decisions

1. **Applied another way.** A line-order text scan is weaker than G1(a), which already checks both exports reach every `docker` call. Added C1 instead: a pre-merge, print-nothing `docker compose config` check of the merge and the `:?` guard (flag read from `--help` first). Added the README (e) count checks for `GROQ_API_KEY_FILE` in `.Config.Env` and the `/run/secrets/groq_api_key` mount.
2. **Applied.** Checked: the `stat` stub in `test_deploy_script.py` prints `ec2-user` for any call, and `deploy.sh` calls `stat -c %U .` as root. G1 now says the stub branches on `-f`.
3. **Applied.** The record goes to `$STUB_STATE/compose-env`, and `_steps` gains `"aws "`. Checked: `_steps` filters by prefix today, so without `"aws "` the new `HAPPY_ORDER` could never match.
4. **Applied.** Design 2 saves the umask and restores it after the `mv`. No new gate: the key file's mode is the invariant, and G1 already asserts it.
5. **Applied.** Design 2 adds `chmod 700` after `mkdir -p`. G1(b) now starts from a pre-made `0o755` dir and asserts `0o700`.
6. **Applied.** README (a) `aws --version` and (d) run through Systems Manager Run Command, `AWS-RunShellScript`, the same path the deploy takes. (d) prints the name, not the value. A missing `aws` already fails safe: the read fails before any compose call.

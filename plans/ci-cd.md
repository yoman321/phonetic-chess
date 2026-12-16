# CI/CD: test on GitHub, deploy to EC2 through SSM

_Status: draft 2026-12-16._ Asked by the user, 2026-12-16: "I need to build a ci/cd pipeline to auto update and build docker on my remote session using aws ec2 instance right now, what do you recommend". Offered three deploy routes; the user answered "SSM + OIDC". Approved: GitHub Actions; tests on pull requests and pushes to `main`; deploy on push to `main` after tests pass, by SSM Run Command with GitHub OIDC (no SSH, no long-lived AWS keys); on the box: git pull, apply `backend/schema.sql`, `docker compose up -d --build`, health check. The user does every AWS step; we write docs and never touch AWS or the box.

## Goal

1. Nothing checks a pull request, so a red `main` can ship.
2. Deploys are manual, and a missed `schema.sql` run breaks AI turns (last handoff).
3. A pipeline that reaches production must not leak secrets, must not run before AWS is set up, and must leave the box in a known state when a step fails.

**Done when:** a pull request runs the test job (full suite on Postgres, lint, build), which fails on any skip but the live-provider one; a push to `main` deploys after the tests pass when `DEPLOY_ENABLED=true`, and with it unset the deploy job is skipped and the run is green; G1-G4 pass; Verify passes; README holds the AWS setup steps.

## Design

### 1. Test job: `.github/workflows/ci.yml`, job `test`

One file: `needs:` only works inside one workflow. `on:` `pull_request` and `push`, each `branches: [main]`. Top-level `permissions: contents: read`. `runs-on: ubuntu-24.04`, `timeout-minutes: 20`.

Steps: `actions/checkout`, `actions/setup-python` (3.12, as the image), `actions/setup-node` (20, as `frontend/Dockerfile`), each pinned to a full SHA, tag in a comment. Then the `docs/project.md` commands: venv + both requirement files; `npm ci`; `backend/scripts/testdb.sh up`; `(cd backend && .venv/bin/pytest -q -rs --junitxml="$RUNNER_TEMP/pytest.xml")`; `backend/.venv/bin/python backend/scripts/check_skips.py "$RUNNER_TEMP/pytest.xml"`; `npm test`; `npm run lint`; `npm run build`. No `-m` filter.

`backend/scripts/check_skips.py` (stdlib `xml.etree`): exit 1 if any skipped testcase is not classname `tests.test_machine_readable_move_prompt_live` with a message starting `needs a real provider and judge`, if zero tests ran, or if the file is missing or empty of testcases. Else exit 0, print `<ran> ran, <n> allowed skips`. XML over grepping `-rs`: stable and gateable. Integration tests already error without a database; this catches a future skip.

### 2. Deploy job and two scripts

Job `deploy`: `needs: test`; `if: github.event_name == 'push' && github.ref == 'refs/heads/main' && vars.DEPLOY_ENABLED == 'true'` (unset → skipped, green); `permissions: contents: read, id-token: write` (the only `id-token`); `concurrency: group: deploy-production, cancel-in-progress: false` (one at a time, never cut midway); `timeout-minutes: 30`. Steps: pinned checkout, then `sh scripts/ci-deploy.sh` with `env:` mapping `AWS_ROLE_ARN`, `AWS_REGION`, `EC2_INSTANCE_ID`, `DEPLOY_DIR` from `vars.*`. Repository variables: none is secret. `${{ }}` appears only in that `env:` block, never in `run:` (script injection).

**No `aws-actions/configure-aws-credentials`.** The runner has the AWS CLI, which assumes a role itself from `AWS_ROLE_ARN` + `AWS_WEB_IDENTITY_TOKEN_FILE`. One less outside action holding credentials, for ~10 gated lines. Before code, the main session confirms in GitHub's OIDC docs the token request (`ACTIONS_ID_TOKEN_REQUEST_URL`, `ACTIONS_ID_TOKEN_REQUEST_TOKEN`, `audience=`, field `value`), in `aws help config-vars` the env vars, and in `aws ssm send-command help` / `get-command-invocation help` every flag (AWS reference pages if no local `aws`; do not install it). Never from memory.

`scripts/ci-deploy.sh` (POSIX sh, on the runner):
1. Validate, exit 2 before any call: `AWS_ROLE_ARN` `^arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]+$`; `AWS_REGION` `^[a-z]{2}(-[a-z]+)+-[0-9]+$`; `EC2_INSTANCE_ID` `^i-[0-9a-f]{8,17}$`; `DEPLOY_DIR` `^/[A-Za-z0-9._/-]+$`; `GITHUB_SHA` `^[0-9a-f]{40}$`. They reach a root shell.
2. `umask 077`; pipe the curl'd token into `python3`, which writes `value` to `$RUNNER_TEMP/oidc-token`. Never in a variable or on stdout. `trap` removes it.
3. Export `AWS_WEB_IDENTITY_TOKEN_FILE`, `AWS_ROLE_SESSION_NAME=gh-deploy-$GITHUB_RUN_ID`.
4. `python3 json.dumps` writes `{"commands": ["cd '<DEPLOY_DIR>' && sh scripts/deploy.sh <GITHUB_SHA>"]}` to `$RUNNER_TEMP/ssm-params.json`; `aws ssm send-command`, document `AWS-RunShellScript`, the one instance; command id as text.
5. Poll the invocation status every 10 s, at most 120 times. Not-yet-registered = pending. On a terminal status print its stdout and stderr; exit 0 only on `Success`, else 1.

`scripts/deploy.sh` (POSIX sh, root via SSM, in `DEPLOY_DIR`). Body in `main() {...}; main "$@"`, so a merge that rewrites the file mid-run changes nothing. One 40-hex sha arg, else exit 2. `set -eu`, never `set -x`. When root, git runs as the repo owner (`stat -c %U .`) via `sudo -u <owner> -H`, so `.git` keeps its owner; docker runs as root. Stop at the first failure:
1. `git fetch origin main`
2. `git merge --ff-only <sha>`: exactly the tested commit; a diverged box fails here, unchanged.
3. `docker compose build`: before the schema, so a failed build changes nothing running.
4. `docker compose up -d db`, then `docker compose exec -T db pg_isready -U phonetic -d phonetic_chess` up to 30 tries, 2 s apart (not `--wait`: box compose version unknown).
5. `docker compose exec -T db psql -U phonetic -d phonetic_chess -v ON_ERROR_STOP=1 -q -f -`, `backend/schema.sql` on stdin.
6. `docker compose up -d`
7. `curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8080/api/sessions/deploy-healthcheck` until `404`, up to 30 tries, 2 s apart. 404 = nginx, backend and a database query all worked (502: no backend; 500: failed query). No new route.

On failure at 6 or 7: `docker compose ps`, print `deploy: health check failed` (or the step), exit 1. Never `compose config` (prints `env_file` values) or `logs`: SSM output lands in Actions logs.

**State after a failure.** Steps 1-2: unchanged. 3-5: new code on disk, old containers serving; schema maybe partly applied, safe since additive and re-run next time. 6-7: new containers maybe up and unhealthy. No automatic rollback (would need a schema rollback). Fix forward on `main`; the next deploy re-runs every step.

### 3. Docs

- `README.md`, Production Deployment: how deploys work, failure states, numbered setup: instance profile with `AmazonSSMManagedInstanceCore`, instance online in SSM; one manual pull on the box (the first deploy needs `scripts/deploy.sh` there), `git fetch` with no prompt as owner; OIDC provider `token.actions.githubusercontent.com`, audience `sts.amazonaws.com`; trust policy (`aud`, and `sub` = `repo:yoman321/phonetic-chess:ref:refs/heads/main`); permission policy (`ssm:SendCommand` on the instance ARN and `arn:aws:ssm:<region>::document/AWS-RunShellScript`; `ssm:GetCommandInvocation`), JSON with placeholders, resource support checked in AWS's Service Authorization Reference; repository variables, `DEPLOY_ENABLED=true` last; a branch rule on `main` requiring `test`.
- `docs/project.md`: Commands (CI runs Verify; `check_skips.py`); Stack → Infra, and Paid calls (Actions minutes); Databases → Production ("agents never touch it; the deploy job does, on push to `main`, once the user sets `DEPLOY_ENABLED`"); the new invariant. `.env.example` unchanged.

## Invariants this keeps

- New (added): CI and deploy hold no secrets and no long-lived AWS keys; AWS access is an OIDC role limited to SSM Run Command on one instance. The deploy never reads, prints or changes `backend/.env`, never prints environment, compose config or container logs, and is off until `DEPLOY_ENABLED` is `true`.
- Compose, Dockerfiles, `nginx.conf` untouched: frontend on `127.0.0.1:8080` only, backend no host port, one gunicorn worker.
- `schema.sql` untouched; the deploy only re-runs it.
- Tests touch only the throwaway database: CI uses `testdb.sh`; G2, G3 run scripts against stubs.

## Gates

All in `backend/tests/`, fast tier. Each first asserts its target file exists (a missing file fails as an assertion). Scripts run with `PATH=<tmp>/bin:/usr/bin:/bin`; stubs log `name argv`; each test asserts every expected stub was reached.

**G1 `test_ci_workflow.py`.** No YAML library: the plan fixes the layout (two-space indent, flow lists, jobs at two spaces under `jobs:`), the test splits jobs on `^  ([\w-]+):$`; a reformat fails loudly. Asserts: jobs exactly `["test", "deploy"]`; both triggers `branches: [main]`; `pull_request_target` 0; top-level `contents: read`; `id-token: write` count 1, in deploy; deploy has `needs: test`, the exact `if:` line, `group: deploy-production`, `cancel-in-progress: false`; every `uses:` matches `@[0-9a-f]{40}`, count 4; counts 0 of `aws-actions`, `secrets.`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `set -x`; every line with `${{` matches `^\s+[A-Z_]+: \$\{\{ vars\.[A-Z_]+ \}\}$`; test job contains `testdb.sh up`, `pytest -q -rs --junitxml`, `check_skips.py`, `npm test`, `npm run lint`, `npm run build`; `not integration` 0.

**G2 `test_deploy_script.py`** (stubs `git docker curl sleep id stat sudo`; temp repo with `backend/schema.sql` and `backend/.env` = `GROQ_API_KEY=gsk_SENTINEL`). (a) Happy: exit 0; log equals the 7 steps in order, 1 `pg_isready`, 1 curl; psql stdin equals `schema.sql` bytes. (b) Each of steps 1, 2, 3, 4 (`up -d db`), 5, 6 exits 3 → exit ≠ 0, no later step logged. (c) `pg_isready` always fails → exit 1 after exactly 30 calls, no psql. (d) curl always `502` → exit 1 after exactly 30 calls, `docker compose ps` once, `health check failed` on stdout; `502, 502, 404` → exit 0, 3 calls. (e) No arg, and `notasha` → exit 2, 0 calls. (f) `id -u` 0, `stat` `ec2-user` → both git calls logged as `sudo -u ec2-user -H git ...`, no docker via sudo. (g) Every case: `gsk_SENTINEL` not in stdout or stderr; `.env` bytes and mtime unchanged; no argv contains `.env`; script text has 0 of `set -x`, `printenv`, `compose config`, `compose logs`, `.env`.

**G3 `test_ci_deploy_script.py`** (stubs `curl aws sleep`; `RUNNER_TEMP` temp). (a) Each of the 5 inputs missing or bad, incl. `DEPLOY_DIR="/opt/x; rm -rf /"` → exit 2, 0 calls. (b) curl gives `{"value":"OIDC_SENTINEL"}`, status `InProgress, InProgress, Success` → exit 0; 1 send-command, 3 polls; argv has `AWS-RunShellScript` and the instance id; params `commands` equals `["cd '/home/ec2-user/phonetic-chess' && sh scripts/deploy.sh <sha>"]`; aws saw `AWS_WEB_IDENTITY_TOKEN_FILE` naming a file holding `OIDC_SENTINEL`; curl URL ends `audience=sts.amazonaws.com`; `OIDC_SENTINEL` not in stdout or stderr. (c) `Failed` → exit 1, command stdout printed; `TimedOut` → 1; always `InProgress` → 1 after exactly 120 polls. Flag spellings follow the checked CLI help.

**G4 `test_check_skips.py`** (synthetic JUnit XML). 5 ran + 11 allowed skips → 0, prints `5 ran, 11 allowed skips`. One skip in `tests.test_x` → 1, output names it. Allowed class, other message → 1. 0 ran + 11 allowed → 1. No testcase → 1. Missing file → ≠ 0.

## Assumptions

- A1. The box's clone has remote `origin`, branch `main`, fetches with no prompt as its owner; the box has `docker compose` v2, `sudo`, GNU `stat`.
- A2. `docker compose build` fits in 2 GB RAM, as manual deploys did.
- A3. Build moved before the schema step: same steps as the user listed, safer failure.
- A4. The probe logs one `get_session: not_found` error per deploy. Harmless.
- A5. CI uses Node 20 to match `frontend/Dockerfile`, though it is past end of life.
- A6. Actions minutes stay in GitHub's free quota; SSM Run Command and OIDC are free.
- A7. A change to `deploy.sh` applies from the deploy after the one that ships it.

## Out of scope

Rollback, image pruning (20 GB disk), building images in CI, a manual redeploy trigger, Node upgrade in the Dockerfile, any AWS or box change. Main session adds these to `BACKLOG.md`.

## Open questions

- **Dependencies:** adds three GitHub-owned actions (`actions/checkout`, `actions/setup-python`, `actions/setup-node`), pinned by SHA. New outside code in CI. Approve?
- **Security:** the role trusts `repo:yoman321/phonetic-chess:ref:refs/heads/main`, so anyone who can push to `main` runs a root command on the box. Alternative: a GitHub environment `production` with a required reviewer (`sub` `...:environment:production`), one click per deploy. Which?
- **Security:** if the repo is public, deploy output (git and build logs) is public in Actions logs. It holds no secrets by design. Accept?

## Order of work

1. Get answers to the open questions. Check OIDC docs, AWS CLI help, action SHAs (`gh api`); log any plan defect.
2. Gates G1-G4 alone; see each fail for the missing file or behavior; commit.
3. `check_skips.py`; make a real JUnit file with the live test skipped and confirm the message field.
4. `deploy.sh`, `ci-deploy.sh`, `ci.yml`.
5. README, `docs/project.md`, BACKLOG.
6. Verify; push; open the pull request; confirm the test job runs and deploy shows skipped.

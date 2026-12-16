# CI/CD: test on GitHub, deploy to EC2 through SSM

_Status: frozen 2026-12-16._ Asked by the user, 2026-12-16: "I need to build a ci/cd pipeline to auto update and build docker on my remote session using aws ec2 instance right now, what do you recommend". Offered three deploy routes; the user answered "SSM + OIDC". Approved: GitHub Actions; tests on pull requests and pushes to `main`; deploy on push to `main` after tests pass, by SSM Run Command with GitHub OIDC (no SSH, no long-lived AWS keys); on the box: git pull, apply `backend/schema.sql`, `docker compose up -d --build`, health check. The user does every AWS step; we write docs and never touch AWS or the box.

## Goal

1. Nothing checks a pull request, so a red `main` can ship.
2. Deploys are manual, and a missed `schema.sql` run breaks AI turns (last handoff).
3. A pipeline that reaches production must not leak secrets, must not run before AWS is set up, and must leave the box in a known state when a step fails.
4. "Deploy" means: pull the code and rebuild and restart the Docker containers on the existing EC2 box. The EC2 machine itself is never created, changed, resized or restarted.

**Done when:** a pull request runs the test job (full suite on Postgres, lint, build), which fails on any skip but the live-provider one; a push to `main` deploys after the tests pass when `DEPLOY_ENABLED=true`, and with it unset the deploy job is skipped and the run is green; G1-G4 pass; Verify passes; README holds the AWS setup steps.

## Design

### 1. Test job: `.github/workflows/ci.yml`, job `test`

One file: `needs:` only works inside one workflow. `on:` `pull_request` and `push`, each `branches: [main]`. Top-level `permissions: contents: read`. `runs-on: ubuntu-24.04`, `timeout-minutes: 20`.

Steps: `actions/checkout`, `actions/setup-python` (3.12, as the image), `actions/setup-node` (20, as `frontend/Dockerfile`), each pinned to a full SHA, tag in a comment. Then the `docs/project.md` commands: venv + both requirement files; `npm ci`; `backend/scripts/testdb.sh up`; `(cd backend && .venv/bin/pytest -q -rs --junitxml="$RUNNER_TEMP/pytest.xml")`; `backend/.venv/bin/python backend/scripts/check_skips.py "$RUNNER_TEMP/pytest.xml"`; `npm test`; `npm run lint`; `npm run build`. No `-m` filter.

`backend/scripts/check_skips.py` (stdlib `xml.etree`): exit 1 if any skipped testcase is not classname `tests.test_machine_readable_move_prompt_live` with a message starting `needs a real provider and judge`, if zero tests ran, or if the file is missing or empty of testcases. Else exit 0, print `<ran> ran, <n> allowed skips`.

### 2. Deploy job and two scripts

Job `deploy`: `needs: test`; `if: github.event_name == 'push' && github.ref == 'refs/heads/main' && vars.DEPLOY_ENABLED == 'true'` (unset → skipped, green); no `environment:`; `permissions: contents: read, id-token: write` (the only `id-token`); `concurrency: group: deploy-production, cancel-in-progress: false`; `timeout-minutes: 40`. Steps: pinned checkout, then `sh scripts/ci-deploy.sh` with `env:` mapping `AWS_ROLE_ARN`, `AWS_REGION`, `EC2_INSTANCE_ID`, `DEPLOY_DIR` from `vars.*`. None is secret. `${{ }}` appears only in that `env:` block, never in `run:` (script injection).

**No `aws-actions/configure-aws-credentials`.** The runner's AWS CLI assumes the role from `AWS_ROLE_ARN`, `AWS_WEB_IDENTITY_TOKEN_FILE`, `AWS_ROLE_SESSION_NAME`, `AWS_REGION`. Token request (checked): header `Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN`, URL `"$ACTIONS_ID_TOKEN_REQUEST_URL&audience=sts.amazonaws.com"`. The response's token field is confirmed in actions/toolkit source before code.

`scripts/ci-deploy.sh` (POSIX sh, on the runner):
1. Validate, exit 2 before any call: `AWS_ROLE_ARN` `^arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]+$`; `AWS_REGION` `^[a-z]{2}(-[a-z]+)+-[0-9]+$`; `EC2_INSTANCE_ID` `^i-[0-9a-f]{8,17}$`; `DEPLOY_DIR` `^/[A-Za-z0-9._/-]+$`; `GITHUB_SHA` `^[0-9a-f]{40}$`. They reach a root shell.
2. `umask 077`; pipe the curl'd JSON into `python3`, which writes the token field to `$RUNNER_TEMP/oidc-token`. Never in a variable or on stdout. `trap` removes it.
3. Export `AWS_WEB_IDENTITY_TOKEN_FILE`, `AWS_ROLE_SESSION_NAME=gh-deploy-$GITHUB_RUN_ID`.
4. `python3 json.dumps` writes `$RUNNER_TEMP/ssm-params.json`: `"executionTimeout": ["1500"]` and `"commands"`, these 8 lines (`<DIR>`, `<SHA>` validated):
   ```
   set -eu
   exec 9>/run/lock/phonetic-chess-deploy.lock
   flock -n 9 || { echo 'deploy: another deploy is running'; exit 1; }
   cd '<DIR>'
   o=$(stat -c %U .)
   sudo -u "$o" -H git fetch origin main
   sudo -u "$o" -H git merge --ff-only <SHA>
   sh scripts/deploy.sh <SHA>
   ```
   Fetch and merge are sent from the tested commit, so the `deploy.sh` that runs is always the one just merged. git runs as the owner so `.git` keeps its owner. The fd-9 lock is inherited by children and frees itself when the last holder dies, even after a kill. Then `aws ssm send-command --instance-ids <id> --document-name AWS-RunShellScript --parameters file://<params> --timeout-seconds 120`, command id from `Command.CommandId`.
5. Poll `get-command-invocation --command-id --instance-id` every 10 s, at most 180 times (1800 s > 120 s to start + 1500 s to run). Pending: `Pending`, `InProgress`, `Delayed`, `Cancelling`, and an aws error naming `InvocationDoesNotExist` (Run Command is eventually consistent). Terminal: `Success`, `Cancelled`, `TimedOut`, `Failed`; print `StandardOutputContent` and `StandardErrorContent`; exit 0 only on `Success`, else 1. Any other aws error, any other status, or 180 polls → exit 1.

`scripts/deploy.sh` (POSIX sh, root via SSM, in `DEPLOY_DIR`). One 40-hex sha arg, else exit 2. `set -eu`, never `set -x`. When root, git runs as the owner (`stat -c %U .`) via `sudo -u <owner> -H`; docker runs as root. Stop at the first failure:
1. `git rev-parse HEAD` equals the sha, else exit 2 (the merge must have run).
2. `docker compose build`: before the schema, so a failed build changes nothing running.
3. `docker compose up -d --no-recreate db` (keeps the old db serving the old backend), then `docker compose exec -T db pg_isready -U phonetic -d phonetic_chess` up to 30 tries, 2 s apart.
4. `docker compose exec -T db psql -U phonetic -d phonetic_chess -v ON_ERROR_STOP=1 -q -f -`, `backend/schema.sql` on stdin.
5. `docker compose up -d` (recreates db too when its image changed: a few seconds down).
6. `curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8080/api/sessions/deploy-healthcheck` until `404`, up to 30 tries, 2 s apart. 404 = nginx, backend and a database query all worked (502: no backend; 500: failed query). No new route.

On failure at 5 or 6: `docker compose ps`, print `deploy: health check failed` (or the step), exit 1. Never `compose config` (prints `env_file` values) or `logs`: SSM output lands in Actions logs.

**State after a failure.** Lock held, fetch, merge: unchanged. Steps 1-4: new code on disk, old containers (db too) serving; schema maybe partly applied, safe (additive, re-run next time). 5-6: new containers maybe up and unhealthy. Killed at 1500 s: as the step it was in; a leftover child holds the lock, so the next deploy fails fast. No rollback. Fix forward on `main`.

### 3. Docs

- `README.md`, Production Deployment: first, plainly: a deploy pulls code and rebuilds the Docker containers on the existing box; it never creates or changes the EC2 machine. Then failure states, and that deploy logs are public if the repo is. Numbered setup: instance profile with `AmazonSSMManagedInstanceCore`, instance online in SSM; `git fetch` works as the owner with no prompt; OIDC provider `token.actions.githubusercontent.com`, audience `sts.amazonaws.com`; trust policy (`aud`; `sub` = `repo:yoman321/phonetic-chess:ref:refs/heads/main`, so every push to `main` deploys); permission policy (`ssm:SendCommand` on the instance ARN and `arn:aws:ssm:<region>::document/AWS-RunShellScript`; `ssm:GetCommandInvocation`), JSON with placeholders, resources checked in AWS's Service Authorization Reference; repository variables, `DEPLOY_ENABLED=true` last; a branch rule on `main` requiring `test`.
- `docs/project.md`: Commands (CI runs Verify; `check_skips.py`); Stack → Infra, and Paid calls (Actions minutes); Databases → Production ("agents never touch it; the deploy job does, on push to `main`, once the user sets `DEPLOY_ENABLED`"); the new invariant. `.env.example` unchanged.

## Invariants this keeps

- New (added): CI and deploy hold no secrets and no long-lived AWS keys; AWS access is an OIDC role limited to SSM Run Command on one instance. The deploy never reads, prints or changes `backend/.env`, never prints environment, compose config or container logs, and is off until `DEPLOY_ENABLED` is `true`. At most one deploy runs on the box at a time.
- Compose, Dockerfiles, `nginx.conf` untouched: frontend on `127.0.0.1:8080` only, backend no host port, one gunicorn worker.
- `schema.sql` untouched; the deploy only re-runs it.
- Tests touch only the throwaway database: CI uses `testdb.sh`; G2, G3 run scripts against stubs.

## Gates

All in `backend/tests/`, fast tier. Each first asserts its target file exists. Scripts run with `PATH=<tmp>/bin:/usr/bin:/bin`; stubs log `name argv`; each test asserts every expected stub was reached. README and `docs/project.md` text is checked by review, not gated.

**G1 `test_ci_workflow.py`.** No YAML library: fixed layout (two-space indent, flow lists, jobs at two spaces under `jobs:`), jobs split on `^  ([\w-]+):$`. Asserts: jobs exactly `["test", "deploy"]`; both triggers `branches: [main]`; `pull_request_target` 0; `environment:` 0; top-level `contents: read`; `id-token: write` count 1, in deploy; deploy has `needs: test`, the exact `if:` line, `group: deploy-production`, `cancel-in-progress: false`; every `uses:` matches `@[0-9a-f]{40}`, count 4; counts 0 of `aws-actions`, `secrets.`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `set -x`; every line with `${{` matches `^\s+[A-Z0-9_]+: \$\{\{ vars\.[A-Z0-9_]+ \}\}$`; test job contains `testdb.sh up`, `pytest -q -rs --junitxml`, `check_skips.py`, `npm test`, `npm run lint`, `npm run build`; `not integration` 0.

**G2 `test_deploy_script.py`** (stubs `git docker curl sleep id stat sudo`; temp dir with `backend/schema.sql` and `backend/.env` = `GROQ_API_KEY=gsk_SENTINEL`; git stub prints the sha for `rev-parse`). (a) Happy: exit 0; log equals steps 1-6 in order, 1 `pg_isready`, 1 curl; db started with `--no-recreate`; psql stdin equals `schema.sql` bytes. (b) Each of steps 1-5 exits 3 → exit ≠ 0, no later step logged. (c) `pg_isready` always fails → exit 1 after exactly 30 calls, no psql. (d) curl always `502` → exit 1 after exactly 30 calls, `docker compose ps` once, `health check failed` on stdout; `502, 502, 404` → exit 0, 3 calls. (e) No arg, and `notasha` → exit 2, 0 calls; HEAD is another sha → exit 2, 0 docker calls. (f) `id -u` 0, `stat` `ec2-user` → git logged as `sudo -u ec2-user -H git ...`, no docker via sudo. (g) Every case: `gsk_SENTINEL` not in stdout or stderr; `.env` bytes and mtime unchanged; no argv contains `.env`; script text has 0 of `set -x`, `printenv`, `compose config`, `compose logs`, `.env`, `fetch`, `merge`.

**G3 `test_ci_deploy_script.py`** (stubs `curl aws sleep`; `RUNNER_TEMP` temp). (a) Each of the 5 inputs missing or bad, incl. `DEPLOY_DIR="/opt/x; rm -rf /"` → exit 2, 0 calls. (b) curl gives a token JSON holding `OIDC_SENTINEL`, statuses `InProgress, Delayed, Success` → exit 0; 1 send-command, 3 polls; argv has `AWS-RunShellScript`, the instance id, `--timeout-seconds 120`; params JSON equals `executionTimeout` `["1500"]` and `commands` the 8 lines above with `/home/ec2-user/phonetic-chess` and the sha; aws saw `AWS_WEB_IDENTITY_TOKEN_FILE` naming a file holding `OIDC_SENTINEL`; curl URL ends `audience=sts.amazonaws.com`; `OIDC_SENTINEL` not in stdout or stderr. (c) `Failed` → exit 1, command stdout printed; `TimedOut` → 1; `Cancelled` → 1; unknown status → 1; always `InProgress` → 1 after exactly 180 polls; first poll errors `InvocationDoesNotExist` then `Success` → 0, 2 polls; first poll another aws error → 1, 1 poll. (d) The 8 lines, lock path swapped for a temp file, run under `sh` in a temp dir with stubs `flock stat sudo git` and a logging `scripts/deploy.sh`: happy → order flock, fetch, merge (both `sudo -u <owner> -H git`), `deploy.sh <sha>`; merge exits 3 → ≠ 0, deploy.sh not reached; flock exits 1 → ≠ 0, `another deploy is running`, no git. (e) Script text has 0 of `set -x`, `printenv`, a bare `env` command, `cat` of the token file.

**G4 `test_check_skips.py`** (synthetic JUnit XML). 5 ran + 11 allowed skips → 0, prints `5 ran, 11 allowed skips`. One skip in `tests.test_x` → 1, output names it. Allowed class, other message → 1. 0 ran + 11 allowed → 1. No testcase → 1. Missing file → ≠ 0.

## Assumptions

- A1. The box's clone has remote `origin`, branch `main`, fetches with no prompt as its owner; the box has `docker compose` v2, `sudo`, GNU `stat`, util-linux `flock`, `/run/lock`.
- A2. `docker compose build` fits in 2 GB RAM and a deploy fits in 1500 s.
- A3. Build moved before the schema step: same steps as the user listed, safer failure.
- A4. The probe logs one `get_session: not_found` error per deploy. Harmless.
- A5. CI uses Node 20 to match `frontend/Dockerfile`, though it is past end of life.
- A6. Actions minutes stay in GitHub's free quota; SSM Run Command and OIDC are free.
- A7. A change to `deploy.sh` applies in the deploy that ships it; a change to the 8 SSM lines applies at once.
- A8. The user's approval of this deploy flow (which applies `schema.sql` to production) covers the `docs/project.md` Databases → Production wording. The pull request lists this.

## Out of scope

Rollback, image pruning (20 GB disk), building images in CI, a manual redeploy trigger, Node upgrade in the Dockerfile, any AWS or box change. Main session adds these to `BACKLOG.md`.

## User answers

2026-12-16:
- Dependencies, the three GitHub-owned actions pinned by SHA: "Yes, add them".
- Security, who may trigger a deploy: "Every push to main". So `sub` stays `repo:yoman321/phonetic-chess:ref:refs/heads/main`, no GitHub environment. Also: "deploy is needed, but not deplying ec2 itself, we just need the docker to rebuild right?" Yes: Goal 4.
- Security, public deploy logs: "Yes, that's fine".

## Order of work

1. Confirm the OIDC token field (actions/toolkit source), the `aws` flags and `file://` params (CLI reference), action SHAs (`gh api`); log any plan defect.
2. Gates G1-G4 alone; see each fail for the missing file or behavior; commit.
3. `check_skips.py`; make a real JUnit file with the live test skipped and confirm the message field.
4. `deploy.sh`, `ci-deploy.sh`, `ci.yml`.
5. README, `docs/project.md`, BACKLOG.
6. Verify; push; open the pull request; confirm the test job runs and deploy shows skipped.

## Review

1. **medium** — Design 2, `deploy.sh` steps 1-2 and "Fix forward on `main`". The script that runs is the old one on disk; it does the merge itself. A bug in steps 1-2, or in the sha check, in a shipped `deploy.sh` means every later deploy runs that bug before it can merge the fix. Fix forward then fails and needs a manual box edit. Smallest fix: after step 2 succeeds, `exec sh scripts/deploy.sh --merged <sha>` so steps 3-7 always run the new script (add a G2 case), or move `git fetch` and `git merge --ff-only` into the SSM command ahead of the script call. Then fix A7.
2. **medium** — Design 2 steps 2 and 5, with `ci-deploy.sh` step 5 (poll limit 120 x 10 s). `AWS-RunShellScript` keeps running on the box after the poller gives up and the job ends. `concurrency` is then released, so the next deploy can overlap a running one (two builds, two schema runs, in 2 GB RAM). Smallest fix: pass `executionTimeout` below the poll window in the params JSON (document and gate it in G3), and have `deploy.sh` take a lock (`flock` or `mkdir`) and exit non-zero if held.
3. **medium** — Open questions block the freeze. The `sub` claim in the trust policy, the deploy job's `environment:` key, G1 (exact `if:` line, `uses` count, `permissions`) and the README text all depend on the Security answer. Fix: Order step 1 must record each answer in the plan, and the gates must be re-derived, before the plan freezes. Do not start G1 against the `ref:refs/heads/main` assumption.
4. **low** — Design 3, `docs/project.md` Databases → Production. The line is rewritten from "never touch" to "the deploy job does". `AGENTS.md` Boundaries says never touch production data, and the plan makes automatic production schema writes. The user approved the deploy flow. The plan should say this approval covers the `docs/project.md` wording, and the pull request should list it as an assumption.
5. **low** — Design 2, `deploy.sh` step 4. After `docker compose build`, `up -d db` recreates the db container whenever its image changed (`db.Dockerfile` bakes `schema.sql`, so any schema edit does it). The old backend loses its database before step 6, and the plan's failure-state text ("old containers serving") is wrong for steps 4-5. Fix: correct the failure-state text, or use `up -d --no-recreate db`. The db image bakes schema only on first init, and step 5 applies the schema anyway.
6. **low** — Gates G3. G2(g) scans the script text for `set -x`, `printenv`, `compose config`, `compose logs` and `.env`, but `ci-deploy.sh` has no such scan. It handles the OIDC token and the invariant says it never prints environment. Fix: add the same text scan for `set -x`, `printenv`, `env` and `echo "$` of token variables to G3.
7. **low** — Gates. The new invariant (no secrets, DEPLOY_ENABLED off by default) and the README and `docs/project.md` edits have no gate beyond G1 and G3. Fix: either state that docs are reviewed, not gated, or add a G1 line asserting `DEPLOY_ENABLED` appears in `README.md`.

## Decisions

1. Applied, second option: fetch and merge moved into the SSM lines sent from the tested commit; `deploy.sh` checks `HEAD` equals the sha; G2 reworked, G3(d) added, A7 fixed; `main() {...}` dropped (nothing rewrites the script mid-run now).
2. Applied: `executionTimeout` `["1500"]`, `--timeout-seconds 120`, poll 180 × 10 s, job 40 min; `flock -n` on fd 9 ahead of fetch, not `mkdir` (a killed run cannot leave it stuck); status sets match the AWS list; `InvocationDoesNotExist` is pending. Gated in G3(b-d).
3. Applied: answers under `## User answers`; `sub` stays `ref:refs/heads/main`, no `environment:` (G1 asserts 0), `uses` count 4 and `if:` unchanged; Goal 4 and README say deploy only rebuilds Docker.
4. Applied: A8; the pull request lists it.
5. Applied: `up -d --no-recreate db`, failure text fixed, G2(a) asserts the flag.
6. Applied: G3(e) text scan. No `echo "$` check: the token is never in a variable, and G3(b) asserts it never reaches output.
7. Applied, first option: docs checked by review, not gated. A README grep tests shape; `DEPLOY_ENABLED` off is gated by G1's `if:` line.

### Build-time amendment, 2026-12-16

8. G1's `${{` pattern was `[A-Z_]+`, which rejects the plan's own `EC2_INSTANCE_ID` (a digit). Widened to `[A-Z0-9_]+` in G1 and the gate. Same invariant: only repository variables are mapped into `env:`. Graded by a fresh `plan-grader` (see below).

   Amendment review:
   - **low** — Item 8, wording. "Same invariant" holds. The pattern stays anchored at both ends, the value must be `vars.<NAME>` and nothing else, and a digit cannot add a `run:` injection path (`run:` is lowercase, so it still fails the key part). The change only stops G1 from failing on `EC2_INSTANCE_ID`, which `ci.yml` line 76 maps. Not weakened. Fix: none to the pattern.
   - **low** — Pre-existing, not from this change. The pattern checks the line's shape but not that it sits under `env:`. An uppercase key under `with:` would pass. Fix: none needed now; `ci.yml` has four such lines, all under the one `env:`.
   - **low** — Item 8 says "Graded by a fresh `plan-grader` (see below)", but the plan was frozen before this edit. This review is that grading. Fix: none; the item is now backed.

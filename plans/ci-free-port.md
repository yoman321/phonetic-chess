# CI: a free port for the throwaway test database

_Status: frozen 2026-12-16._ Offered to the user, 2026-12-16: "Fix the random port clash in CI ... let CI pick a free port each time and tell the tests to use it. On your laptop, nothing changes: it still uses 55432", plus doc notes. The user asked "so on ec2, let the ci pick any unused port?"; answer: no, only GitHub's test machine, EC2 untouched. The user said: "Yes, make it".

## Goal

1. The first `ci.yml` run on `main` (run 49924636707, attempt 1) failed at `testdb.sh up`: `failed to bind host port for 127.0.0.1:55432:172.17.0.2:5432/tcp: address already in use`. A re-run passed. 55432 is in Linux's ephemeral range (32768-60999), so any outgoing connection can hold it. A red `main` blocks deploys.
2. Two deploy-setup failures the user hit are not written down (OIDC trust policy, old buildx). The next person loses the same time.
3. README's one-time setup does not say the box needs buildx 0.17+, so `docker compose build` fails on a fresh box.

**Done when:** in CI, `testdb.sh up` has Docker pick a free 127.0.0.1 port and the backend tests reach it through `TEST_DATABASE_URL`; with no opt-in, `testdb.sh` binds 127.0.0.1:55432 as before; G1-G2 seen failing, then pass; R1-R5 pass; the doc notes below are in; Verify passes; the PR's CI run is green.

## Design

### 1. `backend/scripts/testdb.sh`: opt-in `TESTDB_PORT=auto`

Read `${TESTDB_PORT:-}` once. Empty or unset: today's behavior (`-p 127.0.0.1:55432:5432`, nothing on stdout; `initdb` path keeps `PORT=55432`). `auto`: below. Anything else, on `up`: stderr `testdb.sh: TESTDB_PORT must be empty or auto`, exit 2, no command run. `down` ignores `TESTDB_PORT` (R3); a bad command keeps today's usage error.

**Docker picks the port.** `-p 127.0.0.1::5432` (empty host port): Docker chooses and binds in one step, so nothing can take the port in between. Checked: `docker/go-connections` `nat.ParsePortSpec` reads host IP 127.0.0.1, empty host port, container 5432; the daemon allocates an empty `HostPort`.

**Retry.** Auto mode: up to 3 tries of `docker rm -f pc-test-db` then `docker run`; stop at the first success. Docker's pick might still hit a port a non-Docker socket holds (not checked; A2). All 3 fail: stderr `testdb.sh: docker run failed 3 times`, exit 1. Each `docker run` is an `if`/`||` condition, so `set -e` does not end the loop. Default mode keeps one try: retrying a fixed port does not help.

**Port read back.** After the `pg_isready` loop: `docker port pc-test-db 5432/tcp`. Output must be exactly one line `127.0.0.1:<n>`, `<n>` digits, 1-65535. Else (empty, two lines, other address, `0`, `70000`, letters, non-zero exit): stderr `testdb.sh: could not read the test database port`, exit 1, stdout empty. Checked: Docker's CLI reference prints one `host_ip:host_port` line; a given host IP means no `[::]` twin. The PR's CI run is the live check.

**Output, auto mode.** Stdout exactly one line: `TEST_DATABASE_URL=postgresql://phonetic:phonetic@127.0.0.1:<n>/phonetic_chess`. Stderr one line `testdb.sh: test database on 127.0.0.1:<n>`, so the CI log shows the port. `NAME=value` is the `$GITHUB_ENV` format (checked in GitHub's docs: later steps see it). `<n>` is validated, so nothing else reaches `$GITHUB_ENV`. The stdout line is written last; earlier stdout goes to `/dev/null`, so a failed `up` prints nothing (G1(b)(c), R4).

**No Docker, auto mode:** stderr `testdb.sh: TESTDB_PORT=auto needs Docker`, exit 1, never `initdb` (it cannot pick race-free; CI has Docker).

**`down`:** unchanged in both modes (the container name is fixed). Stays POSIX sh. Header comment gains one line.

### 2. `.github/workflows/ci.yml`

Step "Start the throwaway test database": `run: TESTDB_PORT=auto backend/scripts/testdb.sh up >> "$GITHUB_ENV"`. Later steps, "Backend tests" included, get `TEST_DATABASE_URL`; `conftest.py` already sets `DATABASE_URL` from it and is unchanged. No `${{` added. No `down` step (the runner is discarded, as today).

### 3. Docs

- `docs/gotchas.md`, one line each:
  - deploy fails with `Not authorized to perform sts:AssumeRoleWithWebIdentity` → the deploy role's trust policy must match: provider ARN with the account id, `aud` `sts.amazonaws.com`, `sub` `repo:yoman321/phonetic-chess:ref:refs/heads/main` (README, One-time setup, step 4).
  - deploy fails at build with `compose build requires buildx 0.17.0 or later` → install a newer buildx plugin on the box (README, One-time setup, step 2).
  - The CI cause is removed, so no CI entry. Laptop entry: `testdb.sh up` fails with `address already in use` on 55432 → run `export "$(TESTDB_PORT=auto backend/scripts/testdb.sh up)"`.
- README, One-time setup, step 2: "Check `sudo docker buildx version` shows 0.17 or newer; `docker compose build` needs it", then install, for example v0.39.1 (`t4g` is arm): download `https://github.com/docker/buildx/releases/download/v0.39.1/buildx-v0.39.1.linux-arm64` and `.../v0.39.1/checksums.txt`; `grep 'buildx-v0.39.1.linux-arm64$' checksums.txt | sha256sum -c -` must say `OK`; `sudo install -D -m 755 buildx-v0.39.1.linux-arm64 /usr/local/lib/docker/cli-plugins/docker-buildx`; `sudo docker buildx version`. (The user's own steps.)
- README, Tests (line 154, "127.0.0.1:55432"): add "(CI: `TESTDB_PORT=auto`, a Docker-picked port)" and one sentence on `TESTDB_PORT=auto`.
- `docs/architecture.md` line 547: same clause after "127.0.0.1:55432".
- `docs/project.md`, Databases, test database line: "In CI, `TESTDB_PORT=auto`: Docker picks a free port and `testdb.sh` prints the `TEST_DATABASE_URL` line." Commands unchanged.

## Invariants this keeps

- "The test suite only ever touches the throwaway database on 127.0.0.1:55432 (or `TEST_DATABASE_URL`)" holds word for word: in CI, `TEST_DATABASE_URL` names the same throwaway container on 127.0.0.1. Its text is not changed.
- The throwaway database binds 127.0.0.1 only, in both modes (G1, R1).
- Without `TESTDB_PORT=auto`, 127.0.0.1:55432, Docker or `initdb` (R1, R2).
- `${{` stays out of `run:` lines (ci-cd G1, unchanged).
- Compose, Dockerfiles, both deploy scripts, the deploy job and the box are untouched.
- No secret added: the URL's password is the fixed throwaway one, already in `conftest.py`.

## Gates

Fast tier. Run under `sh` (dash on CI) with `tests/stub_bin.StubBin`; the real `backend/scripts/testdb.sh` in place; `B` = absolute `backend/`. Stubs: `sleep`; `docker`: `version` exits `$DOCKER_VERSION_RC` (0), `run` exits `pick run "$RUN_RC"` (0), `exec` 0, `port` prints `$PORT_OUT` (`127.0.0.1:49153`; `\n` is a newline) and exits `$PORT_RC` (0). `RUN(P)` = `docker run --rm -d --name pc-test-db -p P -e POSTGRES_USER=phonetic -e POSTGRES_PASSWORD=phonetic -e POSTGRES_DB=phonetic_chess phonetic-chess-testdb`.

**G1 `test_testdb_script.py`**, `TESTDB_PORT=auto`, `up`:
- (a) exit 0; stdout exactly `TEST_DATABASE_URL=postgresql://phonetic:phonetic@127.0.0.1:49153/phonetic_chess\n`; stderr exactly `testdb.sh: test database on 127.0.0.1:49153\n`; log in order: `docker version`, `docker build -q -t phonetic-chess-testdb -f B/db.Dockerfile B`, `docker rm -f pc-test-db`, `RUN(127.0.0.1::5432)`, `docker exec pc-test-db pg_isready -U phonetic -d phonetic_chess`, `docker port pc-test-db 5432/tcp`. No line has `55432`.
- (b) `RUN_RC="3 3 0"` → exit 0; 3 rm and 3 run, alternating rm first; 1 port. `RUN_RC=3` → exit 1; 3 runs, 0 exec, 0 port; stdout empty; stderr has `docker run failed 3 times`.
- (c) `PORT_OUT` each of `""`, `127.0.0.1:49153\n[::1]:49153`, `0.0.0.0:49153`, `127.0.0.1:0`, `127.0.0.1:70000`, `127.0.0.1:4915a` → exit 1, stdout empty, stderr has `could not read the test database port`. `PORT_RC=3` → exit ≠ 0, stdout empty.
- (d) `DOCKER_VERSION_RC=1`, with stubs `initdb pg_ctl psql createdb pg_isready` all installed → exit 1, stderr has `TESTDB_PORT=auto needs Docker`; none of the five logged.
- (e) `TESTDB_PORT` each of `55433`, `Auto`, `auto ` → exit 2, 0 logged calls, stderr has `TESTDB_PORT must be empty or auto`.

**G2 `test_ci_workflow.py`, new tests:** the test job has the stripped line `run: TESTDB_PORT=auto backend/scripts/testdb.sh up >> "$GITHUB_ENV"`; file count of `testdb.sh up` is 1; that line comes before the `pytest -q -rs --junitxml` line. (File counts 0 of `55432` and `TEST_DATABASE_URL` moved to R5: amendment 7.)

No existing gate moves; ci-cd G1's `testdb.sh up` needle and `${{` rule hold as written.

**Regression checks** (R1-R4 in `test_testdb_script.py`, R5 in `test_ci_workflow.py`; they pass before the work, so they are not gates; they must still pass):
- R1 `up`, `TESTDB_PORT` unset and `""`: exit 0, stdout empty, log equals G1(a)'s first five lines with `RUN(127.0.0.1:55432:5432)`, 1 run, 0 port.
- R2 `up`, unset, `DOCKER_VERSION_RC=1`, `TMPDIR=<tmp>`, stubs `initdb pg_ctl createdb pg_isready`, `psql` printing `1`: the `pg_ctl` line equals `pg_ctl -D <tmp>/pc-test-db -o -p 55432 -k <tmp>/pc-test-db -c listen_addresses=127.0.0.1 -l <tmp>/pc-test-db/server.log -w start`.
- R3 `down`, `TESTDB_PORT` unset, `auto` and `55433`: exit 0, stdout empty, log `docker version`, `docker rm -f pc-test-db`.
- R4 `up`, `TESTDB_PORT=auto`, `FAIL_MATCH` = the `docker build` line: exit ≠ 0, stdout empty, no `run` logged. (Passes today too, so a regression check, not a gate.)
- R5 `test_ci_workflow.py`: file counts 0 of `55432` and `TEST_DATABASE_URL` (amendment 7).

Docs: checked by review, not gated.

## Assumptions

- A1. `ubuntu-24.04` runners always have Docker; auto mode never needs `initdb`.
- A2. Whether Docker checks non-Docker sockets before handing out an ephemeral port is unchecked; the 3-try retry covers both cases and stays even if Docker retries itself.
- A3. A `--rm -d` container that failed to bind may linger; the `rm -f` before each try clears it.
- A4. The buildx README text is for the user; nothing here runs on the box. The user already upgraded it.
- A5. The URL in `$GITHUB_ENV` is not a secret: the password is the fixed throwaway one, public in `conftest.py`.

## Out of scope

A CI `down` step; a numeric `TESTDB_PORT`; auto mode for `initdb`; changes to `conftest.py`, compose, the deploy job or the box; moving the laptop default off 55432.

## Order of work

1. Checks: done, recorded in Design.
2. G1, G2, R1-R5 alone. See G1 and G2 fail for missing behavior (argv still `55432`, no stdout line, exit 0 on a bad value, no workflow line); R1-R5 pass. Commit.
3. `testdb.sh`. 4. `ci.yml`. 5. Docs.
6. Verify; push `ci-free-port`; open the PR; confirm its CI run is green and logs `testdb.sh: test database on 127.0.0.1:<n>`.

## Review

1. **medium** - Design 1, "Output, auto mode" / G1(a): `TEST_DATABASE_URL` is a fixed throwaway URL built from the validated port, but nothing gates that a failed or partial `up` never writes to stdout. G1(b)/(c) check empty stdout only for retry and port-read failures. Add to G1: `docker build` failing (`FAIL_MATCH` on the build line) gives exit non-zero and empty stdout. Otherwise a non-empty stdout from a failed `up` goes straight into `$GITHUB_ENV`.
2. **low** - Design 1, validation order: the plan says a bad `TESTDB_PORT` exits 2 "on `up`", but does not say what `testdb.sh down` or the usage-error path does with a bad value. R3 covers only unset and `auto`. Fix: add `TESTDB_PORT=55433 down` to R3 (exit 0, same log), or say the value is ignored on `down`.
3. **low** - Design 3, README buildx text: it tells the user to put a downloaded root-owned binary into a Docker plugin path, with no checksum step. Fix: add "check the release's checksum file before `chmod +x`".
4. **low** - Design 3, Docs: `docs/architecture.md` line 547 and `README.md` line 154 state the test database is on 127.0.0.1:55432 with no mention of the CI exception, and `docs/project.md` is the only file the plan updates for that fact. Fix: add one clause to both, or say they are left as laptop-only facts.
5. **low** - G1(d): "stubs `initdb pg_ctl psql createdb pg_isready` never logged" is vacuous unless those stubs are installed. The plan says "stubs" for the R2 case only. Fix: say G1(d) installs all five stubs.
6. **low** - Design 1, Retry: when `docker run` fails 3 times the plan keeps `set -e` semantics unstated. A bare failing `docker run` under `set -e` exits before the retry. Fix: say the run is called inside an `if`/`||` so the loop sees the failure. G1(b) catches it, but only after the build.

## Decisions

1. Applied: R4 (build fails → exit ≠ 0, empty stdout); it passes today, so a regression check, not a gate. Design: stdout line written last.
2. Applied: `down` ignores `TESTDB_PORT`; R3 adds `55433`.
3. Applied: README step 2 lists the user's steps, checksum check included.
4. Applied: CI clause in README line 154 and `docs/architecture.md` line 547.
5. Applied: G1(d) installs all five stubs.
6. Applied: each `docker run` is an `if`/`||` condition.

Main-session checks (port syntax, `docker port`, `$GITHUB_ENV`, buildx assets) recorded in Design.

### Build-time amendment, 2026-12-16

7. G2's "file counts 0 of `55432` and `TEST_DATABASE_URL`" passes before the work (today's `ci.yml` names neither), so it is not a gate. Moved to regression check R5; the rest of G2 is unchanged and fails today. Graded by a fresh `plan-grader` (below).

   Amendment review:
   - No finding on the move itself. It follows AGENTS.md "Tests first": a check that passes before the work is not a gate. The assertion is unchanged and still runs in `test-full`, so nothing is weaker in what is checked.
   - G2 still fails before the work: `ci.yml` today has the bare `testdb.sh up` line, so `CI_TESTDB_LINE in test_job` is False (the first assert fails, for missing behavior, not a typo or import). The `count == 1` and order asserts also hold only once the line exists.
   - **low** - "Done when" says "R1-R4 pass" and Order of work step 2 says "G1, G2, R1-R4". R5 is in neither. Fix: change both to R1-R5.
   - **low** - The Regression checks intro says "same file", but R5 lives in `test_ci_workflow.py` and R1-R4 in `test_testdb_script.py`. Fix: write "R1-R4 same file; R5 in `test_ci_workflow.py`".
   - Decided: both lows applied (R1-R5 in Done when and Order of work; the Regression checks intro names both files).

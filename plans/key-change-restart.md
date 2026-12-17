# Deploy recreates the backend when the Groq key changes

_Status: draft 2026-12-17._ Follow-up to `plans/param-store-secrets.md` (PR #9). Told "A small follow-up change could make the deploy restart the backend whenever the key changes, so editing the key in AWS plus one deploy re-run would be enough. Want me to build that?", the user said: "Yes, build it".

## Goal

1. A new key in Parameter Store does not reach the running backend. `scripts/deploy.sh` writes the new file (atomic `mv`), but `docker compose up -d` keeps a container whose image and config did not change, and the single-file bind mount still points at the old inode. `llm.py` reads the key once at import. Seen live 2026-12-17: the user had to `sudo docker restart` by hand; two test rounds were lost.
2. A deploy with the same key must not restart the backend for nothing: that drops every live game's socket.
3. A deploy that writes a new key and then fails (build, schema, `up`) must not leave the next deploy thinking the key is already live.

**Done when:** a deploy whose key bytes differ from the file on the box (or finds no file, or finds a pending marker from a failed run) runs one forced recreate after `docker compose up -d` and before the health check; a deploy with byte-identical key and no marker runs none; a failed recreate goes through `fail()` and no health check runs; the key is in 0 bytes of output; G1-G5 fail first, then pass; Verify passes; README says one deploy re-run is enough.

## Design

### 1. Detect the change, without reading the key into the shell (`scripts/deploy.sh`, step 2)

After the empty-value check and before the `mv`:

```sh
pending="$secret_dir/recreate-pending"
if ! cmp -s "$new_key" "$secret_dir/groq_api_key"; then
  : > "$pending"
fi
```

- `cmp -s` compares bytes and prints nothing. The key never enters a variable, a `$( )` or output. It exits non-zero when the old file is missing or differs, so both cases mark a recreate. If `cmp` were missing (exit 127), every deploy would recreate: the safe side (A1).
- The comparison runs after the empty check, so a failed or empty read still exits before anything changes (no marker, old file kept; existing tests hold).
- `recreate-pending` is an empty file in the 0700 tmpfs dir (umask 077 is still in force). It holds no key bytes and nothing derived from them. Not in the `trap`: it must survive a failed run.

### 2. Recreate after `up`, clear the marker only on success (step 6)

```sh
docker compose up -d || fail "docker compose up"
if [ -e "$pending" ]; then
  echo "deploy: the key changed, recreating backend and frontend"
  docker compose up -d --no-deps --force-recreate backend frontend || fail "backend recreate"
  rm -f "$pending"
fi
```

- **Marker, not just `cmp`** (Goal 3): a run that writes the new key and dies at build leaves the file equal to Parameter Store. Without the marker the next run sees "same", skips the recreate, and the stale key stays. The marker stays until a recreate succeeds. After a reboot `/run` is empty, so there is no old file and the first deploy recreates: harmless, nothing was running.
- **`--force-recreate`, not `docker compose restart`**: a new container gets fresh mounts from the current file, which compose documents. Whether `restart` re-resolves a single-file bind source after the inode changed is not verified here (the user's manual `docker restart` worked once, but we do not build on one observation). `docker compose up --help` (local v5.1.3) lists both `--force-recreate` and `--no-deps` (checked).
- **`--no-deps`**: never touches `db`. Step 4 keeps `db` from being swapped; this keeps that true.
- **`frontend` too**: nginx resolves `backend` once at start (`frontend/nginx.conf`, `proxy_pass http://backend:5001/`). A recreated backend may get a new IP, and nginx would 502 until it restarts. Recreating the frontend in the same call (compose orders backend first) costs about a second of extra downtime, only on a key change, and the backend recreate already drops every socket. Whether Docker hands the same IP back is not verified (A2).
- **After `up -d`, not instead of it**: `up -d` still does everything it does today. When the image and the key both changed, the backend is recreated twice; a few seconds, rare.
- `fail "backend recreate"` prints `deploy: backend recreate failed` and `docker compose ps`, exits 1, so step 7 never runs.
- Header comment: one line saying a key change forces a recreate and why.

### 3. Docs

- README, Automatic deploys, step 6: "`docker compose up -d`; if the key changed since the last successful recreate, `docker compose up -d --no-deps --force-recreate backend frontend`".
- README, "To change the key": update the parameter, re-run the deploy; the deploy sees the new bytes and recreates the backend and frontend, so in-progress games lose their socket for a few seconds and reconnect. No manual restart. Drop the `BACKLOG.md` sentence.
- README, "After a reboot": unchanged in what the user does. Add no text (the extra recreate there is invisible).
- `BACKLOG.md` (local): remove "Key rotation: a forced backend recreate after the Parameter Store value changes ...".
- `docs/architecture.md` Configuration: after "on tmpfs", add one clause: a deploy that finds new key bytes recreates the backend, since the key is read only at import.

## Invariants this keeps

- Deploy invariant (`docs/project.md`): `deploy.sh` reads the key into a 0600 root-only file on tmpfs and never prints it; never reads `.env`, never prints environment, compose config or container logs. `cmp -s` prints nothing; the marker holds no key data; no new `$(...)` touches the key file.
- One gunicorn worker: the recreate uses the same compose config.
- Compose publishes the frontend on `127.0.0.1:8080` only: the recreated frontend uses the same config.
- An idle game is refused, never deleted: a recreate deletes no rows; game state is in Postgres (`sessions.fen`), and `db` is never recreated (`--no-deps`).
- Sockets only broadcast state: clients rejoin on reconnect (`join_session` on every connect), so a dropped socket loses nothing.

No invariant is changed or removed.

## Gates

All in `backend/tests/test_deploy_script.py`, unit (stub harness, no Docker). New constant `STEP_RECREATE = "docker compose up -d --no-deps --force-recreate backend frontend"`. The `aws` stub prints `gsk_PSTORE_SENTINEL\n`, so "identical" means an old file with exactly those 20 bytes. Every run already goes through `_check_never_leaks` (0 occurrences of either sentinel in stdout and stderr). To count calls of a second run, truncate `box["stubs"].log` between runs.

- **G1, no old file:** rc 0; `calls(STEP_RECREATE)` has length 1; `_steps(box)` equals `[REV, AWS, BUILD, DB, PG_READY, SCHEMA, UP, RECREATE, HEALTH]`; `recreate-pending` does not exist after; `os.listdir(secret_dir) == ["groq_api_key"]`.
- **G2, old file with other bytes** (`_old_key`, `OLD_KEY\n`): rc 0; recreate count 1; `_steps(box).index(STEP_UP) < index(STEP_RECREATE) < index(STEP_HEALTH)`; `curl` count 1; stdout has `deploy: the key changed` once.
- **G3, failing recreate** (`FAIL_MATCH=STEP_RECREATE`, no old file): rc 1; `deploy: backend recreate failed` in stdout; `calls("curl ")` length 0; `calls(PS)` length 1; `recreate-pending` still exists.
- **G4, marker survives a failed run:** run 1, no old file, `FAIL_MATCH=STEP_BUILD`: rc != 0, recreate count 0. Truncate the log. Run 2, same key (file now identical), no failure: rc 0, recreate count 1, marker gone.
- **G5, marker after a failed recreate:** run 1 as G3. Truncate. Run 2, no failure: recreate count 1, health check count 1, marker gone.
- **R1, identical key, no marker** (old file `gsk_PSTORE_SENTINEL\n`, mode 0600): rc 0; recreate count 0; `_steps(box) == HAPPY_ORDER` (today's list, unchanged); no `deploy: the key changed` in stdout. Passes before the change: a regression check, not a gate.
- **R2, text scan:** no non-comment line of `deploy.sh` has both `$(` and `groq_api_key`; the script contains `cmp -s`. The first half passes before; the second fails first.

Existing tests moved to the new spec in the gates commit, never relaxed: `test_happy_path_runs_every_step_in_order` runs with no old file, so its expected list gains `STEP_RECREATE` between `STEP_UP` and `STEP_HEALTH` (add `HAPPY_ORDER_FIRST`; keep `HAPPY_ORDER` for R1). Add `STEP_RECREATE` to `STEPS` so `test_stops_at_the_first_failing_step` covers it. `test_key_read_once_...` keeps `len(records) == len(docker_calls)` (the recreate call sees the same env).

Each gate must fail first for missing behavior: today there is no recreate line (G1, G2, G4, G5 count 0; G3 finds no failing step and runs the health check).

**After merge (manual, C1):** on the box, in the clone, note `sudo docker inspect --format '{{.State.StartedAt}}' $(sudo docker compose ps -q backend)`. Re-run the deploy with no key change: the time must not change. Put a new key in Parameter Store, re-run: the time must change, the deploy must go green, and one AI move must work. Prints times only, never the key.

## Assumptions

- A1. `cmp` (diffutils) is on the Amazon Linux 2023 box. If not, every deploy recreates (safe, but noisy); C1's "no change" run would show it. Not checked on the box.
- A2. After a backend recreate, nginx may hold a stale backend IP. Recreating `frontend` in the same call removes the question; not verified whether Docker reuses the IP.
- A3. `docker compose up -d --no-deps --force-recreate backend frontend` on the box's compose v2 behaves as the local v5.1.3 `--help` says. The flags exist in compose v2 since its start.
- A4. Dropping live sockets on a key change is fine: the user asked for a restart on key change, and clients rejoin.

## Out of scope

- Restart policies and a boot-time key read (stays in `BACKLOG.md`).
- Recreating `frontend` when only the backend image changes (the same stale-IP question, A2, for ordinary deploys). Unverified; goes to `BACKLOG.md`, "Found while working".
- Reading the key on every LLM call instead of at import.

## Order of work

1. Gates commit: G1-G5, R1-R2, moved existing tests. Run; G1-G5 and R2's `cmp -s` half fail for the missing recreate; R1 passes (stated).
2. `scripts/deploy.sh`: Design 1 and 2.
3. Verify (`docs/project.md`). Backend change: say typecheck and backend lint did not run.
4. README, `docs/architecture.md`, `BACKLOG.md` (remove one item, add the Out-of-scope note), `handoff.md`.
5. Build review, PR. C1 goes in the PR body as the user's check after merge.

## Review

1. **Medium.** Gates, "Existing tests moved". `test_stops_at_the_first_failing_step` computes `HAPPY_ORDER[HAPPY_ORDER.index(failing) + 1:]`. With `STEP_RECREATE` added to `STEPS` and absent from `HAPPY_ORDER`, that raises `ValueError`, and the plan only says `HAPPY_ORDER_FIRST` is added. Fix: say that test indexes `HAPPY_ORDER_FIRST` (the no-old-file run it already makes).
2. **Low.** Gates, R2. "The script contains `cmp -s`" asserts text shape, not behaviour. G1, G2, G4 and G5 already fail without the byte compare. Fix: drop that half of R2, or keep it and say it backs the "key never in a `$( )`" invariant only.
3. **Low.** Design 2, `frontend` in the recreate. It rests on an unverified stale-IP guess (A2) and goes beyond "restart the backend on key change". It also adds downtime, and the plan leaves the same guess for ordinary deploys. Fix: either verify once on the box in C1 (add a check that `/api` answers after a key-change deploy without the frontend recreate) and drop `frontend` if it does, or log the choice under `## Decisions` as a stated assumption.
4. **Low.** Design 3, Docs. README Environment Variables (line 168-169, "the backend must restart") and Automatic deploys step 2 are not updated. Step 2 now also marks a pending recreate, and line 169 stays true only for local dev. Fix: add both to the README edit list.
5. **Low.** Design 3 does not touch `docs/project.md`. Its deploy invariant lists what the deploy does and never does. The new recreate and the `recreate-pending` file are a new deploy fact. Fix: add one clause there (adding a fact is allowed; changing an invariant is not).

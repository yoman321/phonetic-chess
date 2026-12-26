# Revert homeserver-qwen (PR #11)

_Status: frozen 2026-12-25. Risk: high (restores invariants, many files; the user approved the restored rules)._

Asked by the user, 2026-12-25: "actually stop the phonetic chess plan for running everyting on the server, the only thing I want to allow is that the llm api hits the home server instead of groq, the rest will continue to run on aws", then "restore first, and then I will tell you how to connect to the llm".

## Goal

1. `main` holds PR #11 (merge commit `cb1f634`), which deleted the AWS deploy path. The app stays on AWS, so the CI `deploy` job and its scripts must come back, or the next merge to `main` cannot deploy to EC2.
2. PR #11 swapped Groq for the homeserver Qwen in the whole app. For now production keeps Groq. The LLM link to homeserver is a later feature, by a method the user will give.

**Done when** `git diff a4205a1 HEAD` is empty except `handoff.md` (rewritten for the new state) and this plan file, and the Verify commands of the restored `docs/project.md` pass, skip check included.

## Design

### 1 and 2: one revert

`git revert -m 1 cb1f634` on branch `revert-homeserver-qwen`, cut from `origin/main` (`cb1f634`). `-m 1` keeps the first parent, `a4205a1`, so the result is `a4205a1`'s tree. No hand edits to code. A revert commit, not a reset: history is never rewritten.

Files the revert restores or removes (from `git diff --name-status cb1f634 a4205a1`):

- Restored: `.github/workflows/ci.yml` (with the `deploy` job), `scripts/deploy.sh`, `scripts/ci-deploy.sh`, `docker-compose.yml`, `docker-compose.prod.yml`, `backend/tests/test_deploy_script.py`, `backend/tests/test_ci_deploy_script.py`, `backend/tests/test_groq_key_file.py`.
- Back to the pre-#11 text: `.env.example`, `README.md`, `backend/controller_operations/llm.py` (Groq client and key file), `backend/db.Dockerfile`, `backend/tests/stub_bin.py`, `test_ci_workflow.py`, `test_llm_call_log.py`, `test_machine_readable_move_prompt.py`, `test_move_prompt_shape.py`, `test_say_move_indicator.py`, `docs/architecture.md`, `docs/gotchas.md`, `docs/project.md`, `frontend/index.html`, `frontend/public/og-image.svg`, `frontend/src/modules/GameView/GameView.jsx`.
- Removed: `compose.yaml`, `compose.dev.yaml`, `backend/tests/test_compose_files.py`, `test_llm_provider.py`, `test_no_aws_no_groq.py`, `test_public_repo.py`, `test_secrets_stay_server_side.py`, `plans/homeserver-qwen.md`, `plans/homeserver-qwen.impl-review.md` (both stay in git history at `cb1f634`).

### handoff.md

Rewritten whole after the revert: PR #11 reverted at the user's request; AWS stays production with Groq; next step is the LLM link, method from the user; the shelved `claude-haiku` note kept; what the user may undo on homeserver by hand.

## Invariants this keeps

The revert brings back `a4205a1`'s `docs/project.md` Invariants word for word (Groq key, AWS deploy, CI `deploy` job rules). The user approved this through the session that started this one: it restores the pre-#11 rules. No invariant is newly written.

## Gates

The gates are the restored tests, run from `a4205a1` against `origin/main`'s tree before the revert, then against the reverted tree.

- G1 `backend/tests/test_deploy_script.py` (unit): fails before (no `scripts/deploy.sh`), all pass after.
- G2 `backend/tests/test_ci_deploy_script.py` (unit): fails before (no `scripts/ci-deploy.sh`), all pass after.
- G3 `backend/tests/test_groq_key_file.py` (unit): fails before (no Groq key-file code in `llm.py`), all pass after.
- G4 `backend/tests/test_ci_workflow.py` from `a4205a1` (unit): fails before (no `deploy` job in `ci.yml`), passes after.
- G5 tree check: `git diff a4205a1 HEAD --name-only` lists only `handoff.md` and `plans/revert-homeserver-qwen.md`.

## Assumptions

- A1 This plan file stays in the repo, so the tree differs from `a4205a1` by it as well as `handoff.md`. `AGENTS.md` wants every feature planned in `plans/`.
- A2 Written by the main session, not the `planner` agent, and graded by one grader on the tree check, because it is a pure revert with no design choices (brief from the starting session).
- A3 Homeserver-side setup (`/home/apps/stacks/phonetic-chess`, a `deploy-watch` line) is outside the repo and stays for the user.

## Out of scope

- The LLM link to homeserver (next feature, after the user says how).
- `.claude/` and PR #12.

## Review round 1

- MEDIUM, Goal "Done when" and Gates: the restored `docs/project.md` has only the host-venv Verify (`.venv/bin/pytest`, `npm`). Homeserver has no venv and no Node, and the restored file has no Docker route (the `docker run --network container:pc-test-db` block is deleted by the revert). The "Verify passes, skip check included" claim cannot be run as written. Fix: state in the plan how Verify runs on homeserver (the same Docker commands from `cb1f634`'s `docs/project.md`, run from the command line, not committed), and that the evidence goes in the PR body.
- MEDIUM, Gates G1-G4: "run from `a4205a1` against `origin/main`'s tree" has no stated method. The tests need the pre-revert tree plus a4205a1's test files, in a throwaway checkout. Fix: name it (for example a temporary worktree of `cb1f634` with `git checkout a4205a1 -- backend/tests/<file>`), and require the failing output to show a missing-file or missing-behavior failure, not an import error. G1/G2 may fail only because the script file is absent; G4 must fail on the missing `deploy` job, not on something else.
- LOW, Gates G5: only a name-list check. Fix: also require `git diff a4205a1 HEAD --stat` to list exactly `plans/revert-homeserver-qwen.md` (plus `handoff.md` later), which makes content drift visible.
- LOW, Invariants: the plan says the user approved the restored rules, but the quoted request approves a revert, not the invariant change by name. Reverting the Invariants (Groq key, AWS deploy, public-repo and privacy rules) is a Stop-and-ask item. Fix: add one line to the PR body naming the removed invariants (`test_public_repo.py` privacy gate, `test_no_aws_no_groq.py`, `test_secrets_stay_server_side.py`) so the user sees them.
- LOW, Design: the plan does not say the removed tests include the privacy gate (`test_public_repo.py`), so public-repo checks (no IPs, no host names) stop running on a public repo. Fix: list it under Out of scope or Assumptions as a known loss.
- NOTE, grader limits: no shell was available to this grader, so checks (1) and (2) (`git diff --name-only`, `git log origin/main..HEAD`) were not run. The file lists in Design were checked by presence on disk only: `docker-compose.yml`, `docker-compose.prod.yml`, `scripts/deploy.sh`, `scripts/ci-deploy.sh`, and the three restored tests exist; `compose.yaml`, `compose.dev.yaml`, and the five removed tests are absent; `ci.yml` has a `deploy` job. Check (3) (`git diff --name-status cb1f634 a4205a1`) was not run.

## Decisions round 1

Decided by the main session (pure revert, no design choices; brief from the starting session).

- MEDIUM, Verify on homeserver: **Applied.** Verify ran with the Docker commands from `cb1f634`'s `docs/project.md` (`python:3.12-slim` with `--network container:pc-test-db`, then `node:20-alpine`), typed on the command line, not committed. Output goes in the PR body. The restored `docs/project.md` stays as `a4205a1` had it: a pure revert.
- MEDIUM, gate method: **Applied.** Method used: `git archive origin/main` into the scratchpad, then `a4205a1`'s `test_deploy_script.py`, `test_ci_deploy_script.py`, `test_groq_key_file.py`, `test_ci_workflow.py` and `stub_bin.py` copied over it, run in `python:3.12-slim`. Result: 25 failed, 50 errors, 17 passed. Every failure names missing behavior: `missing /repo/scripts/deploy.sh` (G1), `missing /repo/scripts/ci-deploy.sh` (G2), `module 'controller_operations.llm' has no attribute ...` and `missing /repo/docker-compose.prod.yml` (G3), `KeyError: 'deploy'` and `assert ['test'] == ['test', 'deploy']` (G4). No import or fixture error.
- LOW, G5 stat: **Applied.** `git diff a4205a1 HEAD --stat` after the revert: only `plans/revert-homeserver-qwen.md`, 53 insertions. `handoff.md` joins it after the rewrite.
- LOW, invariants named: **Applied.** The PR body names the invariants and tests that leave with the revert.
- LOW, privacy gate lost: **Applied.** Added as A4 below. `test_public_repo.py` (no IPs, host names or private-network words in git) leaves with the revert. Restoring it is a candidate for the LLM-link feature, not this revert.
- NOTE, grader had no shell: **Applied.** The main session ran checks (1)-(3): the name list and stat above; `git log origin/main..HEAD` shows only the plan commit and the revert commit, whose parent is the plan commit and whose tree equals `a4205a1`'s plus this plan; the Design lists match `git diff --name-status cb1f634 a4205a1` (34 paths).

No round 2: both mediums only asked the plan to name a method that had already run, with its output recorded above.

- A4 The revert drops `test_public_repo.py`, `test_no_aws_no_groq.py`, `test_secrets_stay_server_side.py`, `test_llm_provider.py` and `test_compose_files.py`, with the post-#11 invariants they guarded (public-repo privacy rule, homeserver compose rules). The repo stays public; until a later feature brings a privacy check back, review is the only guard.

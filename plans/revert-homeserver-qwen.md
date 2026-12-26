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

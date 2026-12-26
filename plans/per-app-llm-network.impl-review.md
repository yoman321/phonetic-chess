# Build review round 1: per-app-llm-network

Three reviewers (security, gates-plan, rules), cross-checked, then one verifier per file. base `origin/main`, since `origin/main`, reviewed up to `7c0d024`. Every finding below was CONFIRMED; 0 were REJECTED. Duplicates kept once.

### security

1. medium - `README.md` step 2: `sudo install -m 600 ... .env.example ... .env` runs unconditionally, though the text says "if it is missing". It would overwrite a real `.env`, and a live database's `DB_PASSWORD`. (SAME AS rules #1, which rated it low.)

### gates-plan

1. medium - Checks C1-C4 (compose config facts, missing key fails, does the LLM check keys, the dev run) are not done; the plan's Done-when needs their output in the PR body.
2. low - `test_compose_files.py` docstring was edited after the gates commit. Plan-ordered (Design 4); `git diff 0a8ad81 HEAD -- backend/tests/` shows only the docstring changed, no assertion. (The rules lens's dispute that assertion edits came later is wrong: they are in the gates commit.)
3. low - `docs/gotchas.md` gained a plan-grader tooling line the plan does not list, unrelated to the feature. (SAME AS rules #3.)
4. low - `BACKLOG.md` is gitignored, so the plan's backlog item is in `handoff.md` instead.

### rules

2. low - `README.md` step 2 says "Set `LLM_API_KEY`", but before the merge `origin/main`'s `.env.example` has no such line.
4. low - `docs/architecture.md`: two edited paragraphs not re-wrapped to the file's ~80 columns.

## Decisions

- security 1 (= rules 1): **Fixed** in the review-fix commit: `sudo test -e .../.env || sudo install -m 600 ...`, with a note on why.
- gates-plan 1: **Fixed** by running C1-C4 before the pull request; output in the PR body. (C1-C3 waited on the user's OK for the command.)
- gates-plan 2: **Rejected** as a defect: the plan orders the docstring edit and no assertion changed. Noted in the PR.
- gates-plan 3 (= rules 3): **Fixed** in the review-fix commit: the line is removed.
- gates-plan 4: **Rejected** as a defect: `BACKLOG.md` is gitignored by the repo; `handoff.md` carries the item, as it says it does. Noted in the PR.
- rules 2: **Fixed** in the review-fix commit: "Add the line `LLM_API_KEY=<this app's key>`", with the reason.
- rules 4: **Fixed** in the review-fix commit: both paragraphs re-wrapped.

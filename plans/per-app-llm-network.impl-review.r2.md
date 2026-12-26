
# Build review round 2

Three fresh reviewers on `git diff 7c0d024 HEAD` (the round 1 fix commit), cross-marked. security: no findings. gates-plan: no findings. rules: 2 lows, checked by the main session against the files (both true); no medium or high, so the review loop stops after this round.

### rules

1. low - `README.md` step 2 (about line 264): "Add the line `LLM_API_KEY=<this app's key>`" is wrong for the template the step just installed. `.env.example` line 17 already has `LLM_API_KEY=`, so a fresh install gets a duplicate key line (empty one, then the real one). Fix: "Set `LLM_API_KEY=<this app's key>` (add the line if an older `.env` has none)".
2. low - `docs/architecture.md` line 522: "a port, on `127.0.0.1:8090`; people reach it through an SSH tunnel. Database data lives under" is 93 columns, past the file's ~80 wrap. The fix commit re-wrapped this paragraph and left one long line. Fix: break after "tunnel." and reflow the rest.

## Decisions round 2

- rules 1: **Fixed**: README step 2 says "Set `LLM_API_KEY=<this app's key>` (add the line if an older `.env` has none)".
- rules 2: **Fixed**: the paragraph is re-wrapped.

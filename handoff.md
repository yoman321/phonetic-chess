# Handoff

_Last updated: 2026-12-15 (single-player-ai)._

## Current work

Feature `single-player-ai`: a single-player game against the AI. Plan: `plans/single-player-ai.md` (frozen). The AI rolls a random mood and picks its move through the same Groq LLM path a human phrase uses. If Groq fails, it plays the first move of `rank_moves`.

User's words (2026-12-15): "the game right now only allows for a 2 player game, make it so that there is an option to play single player against the AI, the mood can be random for the AI, add this option in the FE to select, and handle it in the backend".

Decided by the user in chat, 2026-12-15:
- The AI uses Groq, one paid call per AI move: "use the same LLM api we're using, which is groq right now free tier".
- Fallback move when Groq fails on an AI turn: a narrow "AI turns only" exception to the legal-move invariant, now written into `docs/project.md`.
- The server-held `ai:` token and `POST /sessions/<sid>/ai-turn`: "Yes, go ahead".

Branch `single-player-ai` is cut from `chore/agent-kit`, not `main`, because `main` does not have the agent kit yet (pull request #1, https://github.com/yoman321/phonetic-chess/pull/1, is still open). The pull request for this feature targets `chore/agent-kit` so its diff shows only this work.

## Where it stands

Done: plan, grade, decisions, gates (26 backend + 2 frontend gate tests, all seen failing first, commit d5a0e77), backend, frontend, docs. Verify passed: 280 backend passed, 11 live-provider skips only; 20 frontend passed; lint and build clean. Typecheck and backend lint do not exist (`docs/project.md`).

Checked by hand in the browser against the test database with a fake Groq key: "Play the AI" as black, the AI opened with d4 by itself, answered e5 with dxe5. Both AI moves were the Sunfish fallback, because Groq was unreachable. The real Groq path is covered only by fakes.

Build review: 3 low findings, decided in `plans/single-player-ai.impl-review.md` (1 applied, 1 moved to `BACKLOG.md`, 1 rejected). Verify re-run after the fix: same results.

## Next step

The user reviews the pull request for `single-player-ai` (base `chore/agent-kit`). Merge #1 first; then GitHub retargets this one to `main`.

## Needs the user

- Pull request #1 is still open (agent kit). Its Invariants list needs the user's check.
- Live check done 2026-12-15 with a new Groq key: 5 moves as black against the AI on the test database. All 6 AI moves went through Groq on the first try, each with a mood in chat (confident, playful, confident, bold, cautious, confident). 0 fallbacks, 7 `llm_calls` rows (6 AI + 1 phrase), the "?" explanation worked on an AI move, and 0 AI tokens in the logs. Nothing left to check by hand.

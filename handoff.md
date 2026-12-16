# Handoff

_Last updated: 2026-12-15 (ai-chat-voice, change 4)._

## Current work

Feature `ai-chat-voice`, change 4: pull request #5 (https://github.com/yoman321/phonetic-chess/pull/5, `ai-chat-voice` → `main`). Plan: `plans/ai-chat-voice.md` (frozen, change 4).

The stacked pull requests merged into each other, not into `main`: #1 into `main`, #2 into `chore/agent-kit`, #3 (changes 1-3) into `single-player-ai`. So `main` had none of the AI work. On the user's yes ("Yes, open both"), two pull requests into `main`: #4 (https://github.com/yoman321/phonetic-chess/pull/4, `single-player-ai` → `main`, the already-reviewed #2 and #3; verify passed on a clean worktree: 306 passed, 11 live-provider skips, frontend 20, lint and build exit 0) and #5 (change 4). Merge #4 first; #5's diff is then change 4 only. #3's description was edited by mistake with change 4, then restored to its original.

Change 4, asked 2026-12-15: "there are issues with how the ai is answering, check the handoff about it". Of the handoff's weak spots the user picked "Forgets the chat" and "Bubble vs '?' card", then said of the card: "no this ok, the bubble only explains the mood, make the change for the other issue only". So change 4 is chat memory only. The "?" card still explains the mood (A3, by the user's choice).

Both invariant changes are approved by the user ("Yes, approve both", recorded in the plan's `### Approval`):
- `HEARD` rule: the AI now also gets `CHAT`, up to 6 earlier lines of the same game, oldest first, each at most 140 characters, from human `player_text` and AI `ai_line` only.
- Schema rule: `schema.sql` "only adds tables, columns and indexes".

How it works: new nullable column `moves.ai_line` holds the AI's cleaned line (NULL with no line or on fallback). `insert_move` names `ai_line` only when there is a line, so human and two-player moves still work on a database without the column. `select_chat_before` reads up to 6 rows before `HEARD`'s row that carry a line (human typed text by ply parity, or AI `ai_line`); mood-only AI rows and drag moves take no slot. `_ai_chat` turns them into `("you"|"them", text)` pairs. `build_ai_move_prompt` adds `CHAT` (8 keys) and one system line after SAY. Still one Groq call per AI ply; about 150-330 extra input tokens.

## Where it stands

Change 4: planned, graded (3 medium, 4 low), decided (all applied, 1-2 with the user's approval), frozen. Gates G17-G21 seen failing first (commit ecd23ff): no `ai_line` column, `TypeError` on `ai_line=`, no `CHAT` key, constants 0. G17(b)-(d) passed before by design (they guard that human moves need no new column). Built in four commits.

Deviations, logged here and in the pull request:
- G17a's test matched `INSERT INTO llm_call` (both tables); the plan says `llm_calls` only. `llm_call_attempts.raw_content` keeps the reply verbatim (G1), so the line is rightly there. Fixed the test to the plan (commit 7f91c32). Not a relaxed gate.
- Order of work step 1 said rebuild the test database before the gates; it already had the old schema, so it was rebuilt once, after the schema step. Step 2 said G17 and G18 pass after the schema step; G17a and G18 "line" need `ai_turn` (step 4) and passed after it.

Verify passed: backend 328 passed, 11 skips (all live-provider; G18 and G21 ran on Postgres); frontend 20 passed; lint exit 0; build clean. Typecheck and backend lint do not exist (`docs/project.md`).

Docs updated: `docs/project.md` (two invariant lines changed, one added), `docs/architecture.md` (moves table, AI move section), `README.md` (schema line), `BACKLOG.md` (local only, git-ignored).

Build review of change 4: one medium finding (the G17a edit after the gates commit), applied: kept to the plan's scope and disclosed in #5 (`plans/ai-chat-voice.impl-review.md`). Pushed.

Live check of change 4, 2026-12-15, asked by the user ("Yes, run it"): session `live-mem-b025b3` on the test database, real Groq, mood `confident`. 8 typed messages, 8 AI replies, 8 calls, 8 attempts, 0 retries, 0 fallbacks; `ai_line` stored on all 8 AI rows. The AI kept the chat going and did not repeat its greeting. It recalled "hiking" when asked (msg 5) and brought up "those trails" later (msg 7). Miss: msg 6, "what was I doing before this game?", got "You were hiking!" instead of work. The "work" line was 8 lines back, outside the 6-line window. Small slip: reply 1 said "Taking the center." (the SAY clause asks for no moves or squares). Script: the session scratchpad, not kept in the repo.

## Next step

The user reviews and merges #4, then #5. To try chat memory in the browser, restart the backend first: the test database was rebuilt.

## Needs the user

- **Blocking before deploy:** apply `backend/schema.sql` to the compose `db` and to production before this code runs there. Without it, single-player AI turns fail; two-player games and human moves keep working.
- Memory reaches back 6 lines (3 exchanges). Older facts drop out (live check, msg 6). A bigger window changes the approved invariant: a user decision.
- The test database was rebuilt; the backend left running from before may need a restart.
- Merge order: #4, then #5. Both target `main`.

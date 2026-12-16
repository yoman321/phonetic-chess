# Handoff

_Last updated: 2026-12-16 (ai-chat-voice, change 5)._

## Current work

Feature `ai-chat-voice`, change 5, in pull request #6 (https://github.com/yoman321/phonetic-chess/pull/6, `ai-chat-voice` → `main`). Plan: `plans/ai-chat-voice.md` (frozen, change 5).

`main` now has everything before change 5: #4 (`single-player-ai`, the reviewed #2 and #3) and #5 (change 4) were merged into `main` on 2026-12-16. #5 merged while change 5 was being built, so change 5 went to a new pull request, #6. #3's and #5's descriptions were each edited by mistake after they merged, then restored.

Change 4 (built, reviewed, pushed): the AI's line is stored in `moves.ai_line`, and each AI call gets `CHAT`, recent chat lines of the same game. Both invariant changes approved by the user ("Yes, approve both"). Deviations: G17a narrowed to `llm_calls` after the gates commit, to match the plan (commit 7f91c32; build review finding, disclosed in #5). Live check (session `live-mem-b025b3`, 8 calls, 0 retries): memory worked for recent lines; "what was I doing before this game?" got "hiking" instead of work, because that line was outside the 6-line window; reply 1 said "Taking the center."

Change 5, asked 2026-12-15: "ok so instead of giving the whole chat back to the AI, at each step, ask the Ai when giving back the the theme to compress what it understood of what we were talking about, and then it allows use to give like a rolling window of like the last 5 messages". The new rule was shown to the user, who answered "Yes, approve it" (plan, change 5, `### Approval`).

How change 5 works: the AI's one move call also returns `chat_summary`, its notes on the chat (under 50 words asked, capped at 400 characters by `_clean_say(..., AI_CHAT_SUMMARY_MAX_CHARS)`). They are stored in the new nullable `moves.chat_summary`. The next AI call gets the latest non-NULL notes of this game's AI rows as `CHAT_SUMMARY` (`select_latest_chat_summary`), plus `CHAT`, now 5 lines (was 6). Missing notes store NULL with no retry; the earlier notes stay in force. `_pick_move_from_messages` takes `extra_keys` instead of `say_key`; the human path still returns 2 values and its prompt is unchanged. `insert_move` names `ai_line` and `chat_summary` only when set. Still one Groq call per AI ply.

## Where it stands

Change 5: planned, graded (1 medium, 4 low), decided (all applied; 1 by the user's approval), frozen. Gates G22-G26 seen failing first (commit a7d4575): no `chat_summary` column, no `CHAT_SUMMARY` key, cap 0, `TypeError` on `chat_summary=` and on `_clean_say(..., cap)`. Guards G22(b), G22(d), G24(b) unusable notes, G24(c), G24(e) passed before by design. Built in three commits.

Verify passed: backend 362 passed, 11 skips (all live-provider; G26 ran on Postgres); frontend 20 passed; lint exit 0; build exit 0. Typecheck and backend lint do not exist (`docs/project.md`).

Docs updated: `docs/project.md` (CHAT invariant changed, `chat_summary` line added), `docs/architecture.md`, `BACKLOG.md` (local only, git-ignored: planted instructions can live in the notes).

Build review of change 5: one low finding (a stale comment above `AI_CHAT_MAX_LINES`), applied; Verify re-run, same counts. Pushed; #6 opened.

Live check of change 5, 2026-12-16, asked by the user ("Yes, run it"): session `live-mem-a866c6`, test database, real Groq, mood `confident`, the same 8 messages as change 4's check. 7 AI replies by the LLM (7 calls, 7 attempts, 0 retries; output 67-95 tokens, well under `LLM_MAX_TOKENS` 400); notes stored on all 7. The fix worked: msg 6, "what was I doing before this game?", got "You were just back from work!" (change 4 said "hiking"); msg 5 recalled hiking. The notes carried both facts from msg 4 on. Msg 8 hit Groq's free-tier cap (429, 100 requests per day for this model), so the AI played the engine fallback with no line and no notes, as designed. Weak spots: the notes repeat the opening moves and once got the sides wrong ("against my 1.d4 e5 opening"; the AI was black); reply 2 ("Ready to play?") ignored "just got back from work".

## Next step

The user reviews and merges #6. To try the notes in the browser, restart the backend first: the test database was rebuilt.

## Needs the user

- **Blocking before deploy:** apply `backend/schema.sql` to the compose `db` and to production before `main` (with #5 and #6) runs there. It adds `ai_line` and `chat_summary`. Without them, every AI turn after ply 1 fails, and an AI opening move whose reply has a line or notes fails at its insert after its paid Groq call (the next nudge pays again). Two-player games and human moves keep working.
- Groq's free tier allows 100 requests per day for this model. Past it, every AI move is a silent engine fallback until the limit resets.
- The test database was rebuilt; restart the backend before trying it in the browser.

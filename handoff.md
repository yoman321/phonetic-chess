# Handoff

_Last updated: 2026-12-15 (ai-chat-voice)._

## Current work

Feature `ai-chat-voice`: in a single-player game the AI now says a short, casual line in chat instead of its bare mood word. Plan: `plans/ai-chat-voice.md` (frozen).

User's words (2026-12-15): "just added AI gampley, but now we also need to change how the AI speak. What I want is not like giving orders type of text, but like more of a day to day conversion a person could have".

How it works: `ai_turn` calls the new `llm.pick_ai_move_with_llm`. Its prompt (`build_ai_move_prompt`) asks for one more JSON field, `say`, in the same Groq call that picks the move. No extra paid call. `_clean_say` trims it and caps it at 140 characters. The `move` event's `text` is the line, or the mood if the line is missing. A human's `say_move` keeps `pick_move_with_llm` and its prompt, byte for byte.

Branch `ai-chat-voice` is cut from `single-player-ai`, whose pull request is still open against `chore/agent-kit`. This pull request targets `single-player-ai`, so its diff shows only this work.

## Where it stands

Done: plan, grade (1 medium, 5 low), decisions (all applied), gates (15 new tests + 8 moved, all seen failing first, commit e7ab10d), build (`llm.py`, `sessions_ops.py`), docs (`docs/architecture.md`, new invariant in `docs/project.md`, `BACKLOG.md`).

Verify passed: backend 295 passed, 11 skips (all live-provider); frontend 20 passed; lint and build clean. Typecheck and backend lint do not exist (`docs/project.md`).

Live check, 2026-12-15, real Groq key, test database, through the HTTP API (user approved: "Yes, try it live"). Human white, 3 moves and 2 typed phrases; the AI mated in 5 (Qxf2#). All 5 AI moves went through Groq on the first try, 0 fallbacks, 0 `ai:` in the log, 39-66 completion tokens each. The 5 lines:
- confident: "Right back at you with the same energy."
- bold: "You want to play it wild? Then I will too."
- aggressive: "Let's not play this safe, I want a fight."
- playful: "Who said we have to play it safe, right?"
- bold: "Sorry, no time for games. Here comes the check."

The human's two `say` calls had no `say` field, as designed. Lines were read from `llm_call_attempts.raw_content` through `_clean_say`, not from the browser bubble.

## Next step

The user reviews the pull request (base `single-player-ai`). Build review had no findings.

## Needs the user

- Pull requests for `chore/agent-kit` (#1) and `single-player-ai` are still open. Merge order: #1, then `single-player-ai`, then this one.
- Known gap (A3 in the plan): the bubble shows the line, but "?" explains the mood word.

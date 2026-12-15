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

Not checked: the real Groq voice. Fakes cover the code paths, not how the lines read. That needs a paid run.

## Next step

Build review (`build-reviewer`), then push and open the pull request against `single-player-ai`.

## Needs the user

- Pull requests for `chore/agent-kit` (#1) and `single-player-ai` are still open. Merge order: #1, then `single-player-ai`, then this one.
- A live check with a real Groq key, to hear how the AI actually talks. A few paid calls.
- Known gap (A3 in the plan): the bubble shows the line, but "?" explains the mood word.

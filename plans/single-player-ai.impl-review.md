# Implementation review: single-player-ai

Gates: no test file added by d5a0e77 changed afterwards. Plan steps all built. No new schema, dependency or secret. Token never logged or returned.

1. **Low.** `backend/controller_operations/sessions_ops.py:48` (`_persist_call_log`). The failure log line is prefixed `say_move:`, but `ai_turn` now calls it too. A failed AI log write reads as a say failure. Fix: change the prefix to `persist_call_log:`.

2. **Low.** `backend/controller_operations/sessions_ops.py:334-352` (`ai_turn`). A database error at the moves INSERT or commit (after the paid LLM call) loses that call. The next nudge makes another paid call for the same ply, and this can repeat with no cap. Plan A5 accepts the recovery path but not the repeated cost. Fix: none needed now; note it in `BACKLOG.md` with the rate-limit item.

3. **Low.** `backend/controller_operations/sessions_ops.py:341-356`. `logger.exception("ai_turn: llm_failed_fallback ...")` logs the full SDK exception text. SDK errors can embed a response body fragment. No token or key is in it, but the invariant on request bodies is only held by the SDK. Fix: log `type(e).__name__` and the message of the exception, not the traceback, or leave as is and state the assumption in the pull request.

## Decisions

1. **Applied.** The prefix is now `persist_call_log:`, since `ai_turn` calls it too. No test reads that text.
2. **Applied another way.** No code change. Logged in `BACKLOG.md` next to the rate-limit item. The repeat only happens on a reconnect or reload, so it is bounded by how often the client nudges, which is what the rate-limit item covers.
3. **Rejected.** `say_move` already logs the same SDK exceptions with `logger.exception` (`llm_unavailable`, `llm_bad_response`), so this matches the existing idiom. The SDK never puts the API key in its error text. Stated as an assumption in the pull request.

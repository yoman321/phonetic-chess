# ai-chat-voice implementation review

No findings.

Checked: gate test files unchanged after commit e7ab10d; every plan step built; no new paid call, model or token change; the AI say line never logged beyond the existing raw_content attempt row; the `ai:` token is not in the prompt.

## Change 1

No findings.

Checked: no test file changed after gate commit ef5732f; heard comes from select_last_move with the parity check; HEARD enters only through json.dumps and is cut to 280; human prompt untouched; no new log line carries the typed text; no new call, model or token change; invariant added to docs/project.md; BACKLOG and architecture updated.

## Change 2

No findings.

Checked: no test file changed after gate commit 4bc1963; `ai_mood(sid)` is sha256 of the session id, used once in `ai_turn`, fallback still sets `mood = None`; `random` still imported for `create_session`; no new call, model, token or log line; the `ai:` token plays no part; no schema change; architecture.md, project.md invariant, README.md:66 updated; BACKLOG.md:41 left as history and the player-chosen-mood item is at BACKLOG.md:158.

## Change 3

No findings.

Checked: no test file changed after gate commit 597ee2c; the only moved existing pin is G10's `PINNED` entry, as the plan says; the SAY line and OUT placeholder in `llm.py` match the plan's text byte for byte; ROLE, `_MOOD_MAP`, user JSON, model, `LLM_MAX_TOKENS`, retries and the human prompt untouched; no new call, log line or secret; `docs/architecture.md` updated; no stale "one casual line" in docs.

## Change 4

1. **Medium** - `backend/tests/test_ai_chat_voice.py:675-678` (G17a), commit 7f91c32 after gates commit ecd23ff. A gate test changed after the gates commit. The match went from `"INSERT INTO llm_call"` (2 statements: `llm_calls` and `llm_call_attempts`) with `HI_BACK` absent from all their params, to `"INSERT INTO llm_calls ("` (1 statement). The attempts insert, which carries `raw_content`, is no longer checked for the line. The plan text says `llm_calls`, so this may be a fix to a typo, but `AGENTS.md` says never to loosen a gate, and the change was made inside the build. Smallest fix: keep the scope the plan names and say in the pull request that G17a was edited after the gates commit, why, and show the diff. Do not edit it again.

Checked and clean: no other test file changed after ecd23ff; `ai_line` is named in the INSERT only when not None, and the fallback and mood-only paths never name it; `select_chat_before` filters by parity and `ai_line`, scoped to the session, with no analysis table; `_ai_chat` uses the same parity rule as `heard`; `CHAT` enters only through `json.dumps`, capped at 6 lines of 140 characters; the human prompt, model, `LLM_MAX_TOKENS` and retries are unchanged; no new call and no new log line; the `ai:` token is not used; `schema.sql` only adds a nullable column with `IF NOT EXISTS`; `docs/project.md`, `docs/architecture.md` and `README.md` carry the approved invariant wording.

## Change 5

1. **Low** - `backend/controller_operations/llm.py:158-161`. The comment above `AI_CHAT_MAX_LINES` still says "three exchanges is enough ... (~330 input tokens at most)". The window is now 5 lines and the older chat lives in `CHAT_SUMMARY`, so the comment is wrong about both. Smallest fix: reword to "five lines, then the notes carry the rest" and drop or recompute the token figure.

Checked and clean: no test file changed after gates commit a7d4575; the moved tests were in the gates commit; `chat_summary` is named in the INSERT only when not None, and the fallback, human, drag and two-player inserts never name it; `select_latest_chat_summary` is scoped to the session, to AI parity and to `ply <` the AI's ply, and reads `moves` only; the notes enter the prompt only through `json.dumps`, cut to 400 on read and on write; the system line and OUT schema match the plan byte for byte; missing notes give NULL with no retry and no extra call; model, `LLM_MAX_TOKENS` and retries are unchanged; no new log line, and the notes are in no API field, payload or `llm_calls` param; `schema.sql` only adds a nullable column with `IF NOT EXISTS`; `docs/project.md` carries the approved lines; `docs/architecture.md` and `BACKLOG.md` are updated.

## Decisions

### Change 4

1. **Applied** (the reviewer's smallest fix). G17a stays on `llm_calls` only, the scope the plan names (Gates, G17(a): "`HI_BACK` is in no `llm_calls` param, and no `llm_calls` SQL names `ai_line`"). The gate as first written also matched `llm_call_attempts`, whose `raw_content` keeps the reply verbatim by an earlier gate (G1: `attempts[0][1][6] == reply`). The two could not both pass, so the first version was a typo against the plan, not a check the plan asked for. Not edited again. The pull request names the edit, the reason and the diff (commit 7f91c32).

### Change 5

1. **Applied.** The comment above `AI_CHAT_MAX_LINES` now says five lines word for word, with older chat in the notes (`CHAT_SUMMARY`), and recomputes the bound: 5 lines at 140 characters, about 280 input tokens (was about 330 for 6). Comment only; Verify re-run.

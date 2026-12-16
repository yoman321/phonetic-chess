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

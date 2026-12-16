# claude-haiku: move every LLM call from Groq to the Claude API (Haiku 5.5)

_Status: draft 2026-12-16._

Asked by the user, 2026-12-16: "create a plan to use claude api for tokens, after 7 days", then "I just need you to plan a feature so that we will move to claude api using haiku".

Claude API facts come only from the bundled `claude-api` skill docs (`shared/model-migration.md` § Migrating to Claude Haiku 5.5; `python/claude-api/README.md`; `python/claude-api/tool-use.md` § Structured Outputs). `anthropic` is not installed, so every SDK name below is checked against the installed source in step 1 of the work, before any gate is written.

## Goal

1. Every LLM call goes to Groq (`openai` SDK, `qwen/qwen3.8-27b`). The user wants the Claude API with `claude-haiku-5-5`: the AI move (`pick_ai_move_with_llm`), the human tone move (`pick_move_with_llm`) and the explanation (`explain_move_with_llm`).
2. The request and reply shapes differ: no `temperature`, top-level `system`, no `json_object` mode, a reply can open with `thinking` blocks, and `stop_reason` can be `refusal` or `max_tokens`. If any of these is read wrong, moves fail or an illegal move gets through.
3. The analysis log (`llm_calls`, `llm_call_attempts`) must keep true numbers. A count Claude does not report stays NULL.
4. Docs, env and test fakes name Groq and the openai shape. Left alone, they mislead the next session and break the suite once `openai` is removed.

**Done when:** no production code, `.env.example`, `docker-compose.yml` or `requirements.txt` names Groq or `openai`. All three calls use `anthropic` with `claude-haiku-5-5`. Gates G1-G12 were seen failing first, then pass. Verify (`docs/project.md`) exits 0, with only the live-provider skips. Docs updated.

## Design

### 1. Request (`backend/controller_operations/llm.py`)
- `_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY, timeout=LLM_TIMEOUT, max_retries=SDK_MAX_RETRIES)`. `ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")`, read once at import as today. Passed explicitly so tests can blank it (§5).
- One helper, `_create(client, system, user, keys)`, used by `_pick_move_from_messages` and `explain_move_with_llm`. One place means the two calls' settings cannot drift. It calls `client.messages.with_raw_response.create(...)` with exactly these arguments:
  - `model=LLM_MODEL`
  - `max_tokens=LLM_MAX_TOKENS`
  - `system=system`: the top-level parameter. No `role: system` message.
  - `messages=[{"role": "user", "content": user}]`
  - `thinking=` and `output_config={"effort": ..., "format": {"type": "json_schema", "schema": _schema(keys)}}`
  - No `temperature`, `top_p`, `top_k`, `response_format` or `extra_body`. Haiku 5.5 returns 400 on sampling values.
- `_schema(keys)` builds an object schema. Every key is a required string, and `additionalProperties` is `false`. The keys are:
  - human move: `("uci", "tone_summary")`
  - AI move: those two plus `extra_keys`, giving `say` and `chat_summary`
  - explanation: `("intent", "rationale")`

  Why structured output: Groq's `json_object` mode guaranteed JSON, and Claude has no such mode. `output_config.format` is the replacement. With it, an unparseable reply (a paid retry) only happens on truncation.
- The prompt builders are unchanged: `build_move_prompt`, `build_ai_move_prompt` and the explain text. They keep their "OUT: JSON only" lines. This is the smallest change, and the prompt gates (G7, G10, G15, G16, G19, G23 of earlier plans) stay valid.
- Thinking. `_thinking_config(effort)` maps `LLM_REASONING_EFFORT`:
  - `none` (the default) → `thinking={"type": "disabled"}`, effort `"low"`.
  - `low` | `medium` | `high` → `{"type": "adaptive"}` with that effort.
  - Anything else raises `ValueError`. It is called at import, so a bad value fails at startup, not on a paid call.

  Why `disabled` + `low` for moves and explanations alike:
  - Today's calls run with thinking off.
  - Move picking runs once per move, inside `LLM_TIMEOUT`.
  - Thinking counts toward `max_tokens` (400). It could truncate the JSON and burn paid retries.
  - The docs allow `disabled` at effort low/medium/high, and call `low` the level for chat and simple high-volume work.

  `xhigh`/`max` are refused because `disabled` 400s with them, and they cost the most.
- `LLM_MAX_TOKENS` stays 400. Measured replies were 67-102 tokens on Qwen. Even with the newer tokenizer's roughly +30%, that is far below 400.
- `SDK_MAX_RETRIES` stays 3: the same HTTP behavior and the same `llm_calls.sdk_max_retries`. The SDK default of 2 would change both. `LLM_TIMEOUT` stays 30.
- `LLM_MODEL` default becomes `claude-haiku-5-5`.

### 2. Reply (`_reply_text(resp)`, shared by both loops)
- First, `resp.stop_reason == "refusal"` raises `_BadShapeError(f"llm refused: category={category}")`, where category comes from `stop_details`. This check runs before `content` is read.
- Second, `stop_reason == "max_tokens"` raises `_BadShapeError("llm hit max_tokens")`.
- Then it returns the `.text` of the first block whose `type == "text"`. No text block raises `_BadShapeError`. `thinking` blocks are skipped.
- Both are `bad_shape` attempts. They are retried like every content failure, up to `LLM_MAX_RETRIES`.

  Why retry a refusal instead of failing at once:
  - It reuses the existing loop.
  - It needs no new `outcome` value, so the CHECK constraints in `schema.sql` are untouched.
  - A sampled decision can differ on a second try.
  - The extra cost is at most 2 calls (about $0.0004).
- After the retries:
  - A human move fails as `llm_bad_response` 502, because `ValueError` is mapped in `say_move`.
  - An AI turn plays `rank_moves[0]` through the existing `except Exception` fallback in `ai_turn`, with NULL context and no call log.
  - An explanation fails as `llm_bad_response`.

  No caller in `sessions_ops.py` changes.
- Transport errors: `anthropic.APIConnectionError`, `APITimeoutError` and `APIStatusError` still become `TimeoutError`, which callers map to `llm_unavailable`. Same `status_code`/`error_detail` logging as today.

### 3. Usage mapping (`CallLog.add_attempt`, `queries/llm_calls.save_explanation`)
- `prompt_tokens` ← `usage.input_tokens`.
- `completion_tokens` ← `usage.output_tokens`.
- `reasoning_tokens` ← always NULL. Claude reports no separate thinking count, and NULL, never 0, is the invariant.
- `explain_prompt_tokens`/`explain_completion_tokens` ← the same two fields.
- `usage is None` → all NULL.
- Prompt caching is not used: no `cache_control` is sent. The `cache_*` fields are not stored.
- **No column changes. `schema.sql` is untouched.** `llm_calls.model` records `claude-haiku-5-5`, so `llm_call_metrics` (grouped by model) keeps Groq and Claude rows apart.

### 4. SDK retries
Today, `sdk_retries` comes from `raw.retries_taken` on the openai raw response. The anthropic raw wrapper is expected to have the same attribute (A1). It is read the same way. `CallLog` keeps `sdk_max_retries = _client.max_retries` (3). The `LLM_MAX_RETRIES` cap of 3 is unchanged.

### 5. Env, secrets, Groq removal
- `ANTHROPIC_API_KEY` replaces `GROQ_API_KEY`. `GROQ_BASE_URL` and `extra_body` (`reasoning_format`) are deleted.
- **Groq is removed outright, with no switch.** Why: a switch keeps two request shapes, two reply readers, two sets of fakes and two paid providers. Removing it is the smaller lasting change. The user asked to "move to" Claude.
- `backend/requirements.txt`: drop `openai>=1.30,<2` and add `anthropic==<exact version>` (Open question Q1).
- `backend/tests/conftest.py`: unless `LLM_LIVE == "1"`, set `os.environ["ANTHROPIC_API_KEY"] = ""` before anything imports `llm`. Why: `.claude/settings.json` allows `api.anthropic.com`. The sandbox no longer blocks a test that forgets its fake, the way it blocked Groq. `load_dotenv()` must not then fill in a real key; check `python-dotenv`'s override default in the installed source.

### 6. Test fakes move to the Anthropic shape
Same commit as the gates. No assertion is relaxed.
- What every fake returns now: a raw wrapper with `retries_taken` and `.parse()`, whose message has `.content` (a list of blocks with `.type`/`.text`), `.stop_reason` and `.usage(input_tokens, output_tokens)`. The fake is reached through `_client.messages.with_raw_response.create`.
- Files:
  - `test_llm_call_log.py`: `_completion`, `_FakeClient`, the error builders. It drops the `openai`/`httpx` imports and uses the SDK's own error classes, built as the installed source says.
  - `benchmark_support.py`: `FakeProvider`, `Usage(input_tokens, output_tokens)`, and `messages()`, which returns `(kwargs["system"], user)`.
  - `test_machine_readable_move_prompt.py`: the settings test (lines 246-254), `_case_of`, the `APIConnectionError` imports, and the "only llm.py builds prompts" marker, now `"role": "user"` (lines 148-158).
  - `test_move_prompt_shape.py`: `_Recorder`, `_prompts`, the settings test (lines 278-288).
  - `test_notation_tolerant_moves.py`
  - `test_single_player_ai.py`, around lines 290-317
  - `test_ai_chat_voice.py`
  - `test_lazy_explanations.py`: the usage test now uses `input_tokens`/`output_tokens`.
- `plans/machine-readable-move-prompt/run.py`: `_DurableAttemptLog.add_attempt` reads `input_tokens`/`output_tokens`, so its fast-tier gates keep working. The live test stays skipped.

### 7. Docs
- `docs/project.md`:
  - Stack: "the `anthropic` SDK calling the Claude API (`claude-haiku-5-5`)".
  - Lockfiles line: all pinned.
  - Paid calls: Claude, not Groq.
  - Settings that raise the bill: `LLM_REASONING_EFFORT`, where anything but `none` turns thinking on and thinking bills as output.
  - The secrets invariant (Q3).
- `README.md`:
  - setup lines 92 and 95
  - env lines 165-171
  - flow lines 54, 66 and 85
  - cost and spend cap lines 188-191, which point to a Claude Console spend limit
  - live benchmark lines 36-44
- `.env.example` and the `docker-compose.yml` comment (lines 5-6).
- `docs/architecture.md`: lines 28, 73, 250, 482-492 and 534.
- `docs/gotchas.md`:
  - The stale-key entry now names `ANTHROPIC_API_KEY`.
  - The `api.groq.com` sandbox entry is replaced by: "the sandbox allows `api.anthropic.com`; only fakes keep tests free".

## Invariants this keeps

- **Legal moves:** the answer is still checked against `valid_ucis`, the full legal set. A refusal or truncation never plays a move. The AI fallback is unchanged.
- **Missing stays null:** `reasoning_tokens` is NULL, and usage `None` gives NULLs. `sdk_retries` is NULL only if A1 is false.
- **`LLM_MAX_RETRIES` ≤ 3:** the loop is unchanged.
- **Secrets:** `ANTHROPIC_API_KEY` never reaches a log line, `error_detail`, an error body or the bundle.
- **Analysis writes:** they still never change a move's result. Failed or fallback moves still write no `llm_calls` row.
- **The AI's one call:** the chat line and notes still come from the one call. A missing `say`/`chat_summary` still gives NULL with no retry. An empty string from the schema gives `_clean_say` → None.
- **`schema.sql` only adds:** nothing changes there.
- **Test database only:** no gate makes a live call.

## Gates

`backend/tests/test_claude_haiku.py` is unit-tier unless marked. Every gate uses a recording fake on `llm._client`.

- **G1** `pick_move_with_llm` makes exactly 1 `create`. Its kwargs:
  - `model == "claude-haiku-5-5"`, `max_tokens == 400`
  - `system ==` the builder's system string
  - `messages == [{"role": "user", "content": <builder's user>}]`, length 1
  - `thinking == {"type": "disabled"}`
  - `output_config["effort"] == "low"`
  - `output_config["format"]["schema"]["required"] == ["uci", "tone_summary"]`, with `additionalProperties is False`
  - none of `temperature`, `top_p`, `top_k`, `response_format`, `extra_body` present
- **G2** `required` lists: AI move is `["uci", "tone_summary", "say", "chat_summary"]`; explanation is `["intent", "rationale"]`. The explanation's `model`, `max_tokens`, `thinking` and `effort` equal G1's.
- **G3** `_thinking_config`:
  - `"none"` → (`{"type": "disabled"}`, `"low"`)
  - `"medium"` → (`{"type": "adaptive"}`, `"medium"`)
  - `"default"`, `"xhigh"` and `""` each raise `ValueError`
- **G4** Content `[thinking block, text block {"uci":"e2e4",...}]` returns `("e2e4", tone)` after 1 call and 1 attempt row.
- **G5** `stop_reason == "refusal"` on every reply:
  - `pick_move_with_llm` raises `ValueError`, not `TimeoutError`.
  - There are exactly 3 calls and 3 attempt rows, each `bad_shape`, each with `"refused"` in `error_detail`.
  - `say_move` (FakeCursor) raises `ApiError` `llm_bad_response`, 502.
  - `ai_turn` (FakeCursor) inserts `rank_moves(board)[0][0]` with no `player_text`.
- **G6** Reply 1 is `stop_reason "max_tokens"` with text `{"uci":"e2e4","tone`. Reply 2 is valid. The pick returns after 2 calls. Attempt 1 outcome is `bad_shape`.
- **G7** A reply with only a thinking block and `end_turn` gives `bad_shape`.
- **G8** (integration; moved from `test_llm_call_log.py` lines 646-674 and `test_lazy_explanations.py` line 474):
  - Usage (101, 37) → `prompt_tokens` 101, `completion_tokens` 37, `reasoning_tokens` NULL.
  - Usage `None` → 3 NULLs.
  - Explain usage (266, 70) → `explain_prompt_tokens` 266, `explain_completion_tokens` 70.
- **G9** A fake `retries_taken = 2` gives attempt row `sdk_retries == 2`. `CallLog(...).sdk_max_retries == 3`. The second assertion is a guard: it passes before the change.
- **G10** `anthropic.APIConnectionError`, `APITimeoutError` and `APIStatusError(429)` each make 1 call, then `TimeoutError`. `say_move` → `llm_unavailable` 502.
- **G11** No Groq is left:
  - `llm` has no `GROQ_API_KEY` or `GROQ_BASE_URL`.
  - A case-insensitive search for `groq|openai` gives 0 matches in `backend/**/*.py` (excluding `.venv`, `vendor`), `requirements.txt`, `.env.example` and `docker-compose.yml`.
  - `requirements.txt` has exactly 1 line matching `^anthropic==\d`.
- **G12** Secrets and test safety:
  - With `LLM_LIVE` unset, `os.environ["ANTHROPIC_API_KEY"] == ""` and `llm.ANTHROPIC_API_KEY == ""`.
  - With `_client` built with key `"sk-ant-SENTINEL"`, run a transport failure and a refusal run. Then 0 occurrences of `SENTINEL` in caplog text, in every `attempt_rows` value, and in `call_record()`.

## Assumptions

- **A1:** The anthropic raw response exposes `retries_taken`, and `Anthropic(api_key="")` does not raise at construction. Both are unverified: the package is not installed. Step 1 reads the installed source. If either is false, stop, amend this plan (for example, `sdk_retries` NULL), and re-grade.
- **A2:** The pinned SDK's `messages.create` accepts `output_config` (effort and format together) and `thinking={"type": "disabled"}`, and the response has `stop_details.category`. Checked in `anthropic/types/` in step 1.
- **A3:** `anthropic`'s sync client (on `httpx2`) works under gunicorn's gevent worker and on Python 3.12/3.14. Not provable without a live call. It is checked by the post-build smoke test (Q2).
- **A4:** "After 7 days" means when the switch ships, not date logic in code. The user merges and deploys when ready. Production `backend/.env` needs `ANTHROPIC_API_KEY` before the deploy. Without it, every human move fails `llm_unavailable` and every AI move falls back to the engine.
- **A5:** Thinking off with effort `low` gives chat lines as good as Qwen's. Judged in the smoke test, not gated.
- **A6:** Refusals are rare on chess prompts. If a player's text trips `general_harms`, that move fails after 3 tries, which the player sees as `llm_bad_response`.

## Out of scope (→ `BACKLOG.md`)

- Prompt caching. The AI system prompt may pass the 512-token minimum. If caching is added, `prompt_tokens` must add the cache fields.
- Re-running or recalibrating the machine-readable-move-prompt benchmark on Claude. Its thresholds and `TEMPERATURE` metadata in `run.py` were set on Groq. Running it is 60 paid calls.
- `plans/llm-token-optimization/scripts/*.py`, which import `openai` and will no longer run.
- A Groq fallback switch, streaming, Bedrock/Vertex.

## Order of work

1. The user answers Q1-Q3. Install the pinned `anthropic`. Read its installed source for A1, A2, the error-class constructors and the response types. Then read `python-dotenv` for its override default.
2. Gates G1-G12, with the fakes moved (§6), in one commit. Run them and show each failing for missing behavior. G9's `sdk_max_retries` assertion passes before, by design.
3. Build `llm.py` (§1-§5), `queries/llm_calls.py`, `requirements.txt`, `conftest.py` and `run.py`.
4. Docs (§7). Run Verify.
5. Optional live smoke check (Q2): with the user's OK, a few moves on the test database to check A3 and A5.

## Open questions

- **Q1 (dependency):** add `anthropic` at an exact pin (the latest 1.x at install time). It brings `httpx2` and its own dependencies. Also remove `openai`, which removes `httpx` from the venv.
- **Q2 (money):** a new paid service, the Claude API, billed to the user's Anthropic account. Groq today is free tier. Haiku 5.5 costs $0.10 per million input tokens and $0.50 per million output tokens. The estimates below come from Qwen-era token counts plus 30%, not measured on Haiku:

  | Call | Input tokens | Output tokens | Cost per call |
  |---|---|---|---|
  | AI move | about 1,400 | about 130 | about $0.0002 |
  | Human tone move | about 600 | about 60 | about $0.0001 |
  | Explanation | about 350 | about 90 | about $0.00008 |

  - Worst case, with 3 content attempts, is 3 times those figures.
  - A 40-move single-player game is about $0.012.
  - The `claude-haiku-5-5` default model is part of this question.
  - The post-build smoke check is a few paid calls and needs the user's OK.
- **Q3 (invariant):** in `docs/project.md` → Invariants, only the key's name changes:
  - Old: "Secrets are never logged and never returned by the API. `GROQ_API_KEY` never reaches a log line, an error body or the frontend bundle. A player token goes only to its own player: never into a log line or a socket broadcast."
  - New: "Secrets are never logged and never returned by the API. `ANTHROPIC_API_KEY` never reaches a log line, an error body or the frontend bundle. A player token goes only to its own player: never into a log line or a socket broadcast."

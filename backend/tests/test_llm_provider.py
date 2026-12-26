"""plans/llm-tailscale.md: the AI's LLM is homeserver's shared Qwen
(llama.cpp, OpenAI-compatible), reached over Tailscale. No key, no Groq.

G1 defaults and env, in a fresh process. G2 the request body. G7 no test
reaches a real LLM (N4). G8 no LLM error text that can hold the URL reaches
the API `detail`. R1 and R4 are guards that pass before and after.
"""
import json
import subprocess
import sys
from types import SimpleNamespace

import chess
import httpx
import openai
import pytest
from openai import APIConnectionError, APIStatusError, APITimeoutError

from controller_operations import llm, sessions_ops
from controller_operations.engine import rank_moves
from tests.conftest import START_FEN, FakeCursor
from tests.stub_bin import REPO_ROOT
from tests.test_single_player_ai import AFTER_E4, E4_ROW, _ai_game, _db

BACKEND = REPO_ROOT / "backend"
SENTINEL_URL = "https://llm-sentinel.invalid/v1"
CANDIDATES = [("e2e4", "e4"), ("d2d4", "d4")]

# --- G1: defaults and env, each case in a fresh process ---------------------

PROBE = r"""
import json
import controller_operations.llm as llm
rec = None
if llm.LLM_REASONING_EFFORT == "high":
    rec = llm.CallLog("s", 1, "f", "t", [], None).call_record()
print(json.dumps({
    "base_url": llm.LLM_BASE_URL,
    "client_base_url": str(llm._client.base_url).rstrip("/"),
    "model": llm.LLM_MODEL,
    "effort": llm.LLM_REASONING_EFFORT,
    "api_key": llm._client.api_key,
    "max_tokens": llm.LLM_MAX_TOKENS,
    "timeout": llm._client.timeout,
    "max_retries": llm._client.max_retries,
    "record_effort": rec and rec["reasoning_effort"],
    "record_sdk_max_retries": rec and rec["sdk_max_retries"],
    "has_old_names": [hasattr(llm, n) for n in
                      ("GROQ_API_KEY", "GROQ_BASE_URL", "_read_groq_key", "LLM_API_KEY")],
}))
"""


def _import_llm(tmp_path, env=None):
    full = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), **(env or {})}
    return subprocess.run([sys.executable, "-c", PROBE], cwd=BACKEND, env=full,
                          capture_output=True, text=True, timeout=60)


def _values(result):
    assert result.returncode == 0, result.stderr[-2000:]
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_g1_defaults_with_an_empty_env(tmp_path):
    v = _values(_import_llm(tmp_path))
    assert v["base_url"] == "http://127.0.0.1:8080/v1"
    assert v["client_base_url"] == "http://127.0.0.1:8080/v1"
    assert v["model"] == "qwen4-35b-a3b"
    assert v["effort"] == "off"
    assert v["api_key"] == "not-needed"
    assert v["max_tokens"] == 400
    assert v["timeout"] == 30
    assert v["max_retries"] == 3
    assert v["has_old_names"] == [False, False, False, False]


def test_g1_base_url_from_env_and_no_key_read(tmp_path):
    result = _import_llm(tmp_path, {
        "LLM_BASE_URL": "http://10.0.2.2:8080/v1",
        "OPENAI_API_KEY": "K_SENTINEL",
        "GROQ_API_KEY_FILE": "/nonexistent",
    })
    v = _values(result)
    assert v["base_url"] == "http://10.0.2.2:8080/v1"
    assert v["client_base_url"] == "http://10.0.2.2:8080/v1"
    assert v["api_key"] == "not-needed"
    assert (result.stdout + result.stderr).count("K_SENTINEL") == 0


def test_g1_empty_base_url_gives_the_default(tmp_path):
    v = _values(_import_llm(tmp_path, {"LLM_BASE_URL": ""}))
    assert v["base_url"] == "http://127.0.0.1:8080/v1"
    assert v["client_base_url"] == "http://127.0.0.1:8080/v1"


def test_g1_effort_from_env_reaches_the_call_record(tmp_path):
    v = _values(_import_llm(tmp_path, {"LLM_REASONING_EFFORT": "high"}))
    assert v["effort"] == "high"
    assert v["record_effort"] == "high"
    assert v["record_sdk_max_retries"] == 3


# --- G2: what each call sends -------------------------------------------------

class _Recorder:
    """Stands in for the OpenAI client; answers each call with `reply`."""

    def __init__(self, reply):
        self.reply = reply
        self.calls = []
        self.max_retries = 3
        self.chat = self
        self.completions = self
        self.with_raw_response = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=json.dumps(self.reply))
        completion = SimpleNamespace(
            choices=[SimpleNamespace(message=message)], usage=None)
        return SimpleNamespace(retries_taken=0, parse=lambda: completion)


def test_g2_every_call_sends_only_the_effort_and_the_qwen_settings(monkeypatch):
    monkeypatch.setattr(llm, "LLM_MODEL", "qwen4-35b-a3b")
    monkeypatch.setattr(llm, "LLM_MAX_TOKENS", 400)
    monkeypatch.setattr(llm, "LLM_REASONING_EFFORT", "off")
    move = _Recorder({"uci": "e2e4", "tone_summary": "calm"})
    ai = _Recorder({"uci": "e2e4", "tone_summary": "calm", "say": "hi",
                    "chat_summary": None})
    explain = _Recorder({"intent": "an intent", "rationale": "a why"})
    monkeypatch.setattr(llm, "_client", explain)

    llm.pick_move_with_llm("go", START_FEN, CANDIDATES, _client_override=move)
    llm.pick_ai_move_with_llm("calm", START_FEN, CANDIDATES, _client_override=ai)
    llm.explain_move_with_llm("go", START_FEN, "", "e2e4", "e4")

    calls = move.calls + ai.calls + explain.calls
    assert len(calls) == 3
    for kwargs in calls:
        assert kwargs["extra_body"] == {"reasoning_effort": "off"}
        assert len(kwargs["extra_body"]) == 1
        assert kwargs["max_tokens"] == 400
        assert kwargs["model"] == "qwen4-35b-a3b"


# --- G7: no test reaches a real LLM (N4) ------------------------------------

def test_g7_a_forgotten_fake_is_caught_even_behind_the_ai_fallback(socketio):
    # No fake here on purpose: conftest's autouse guard must stand in.
    assert not isinstance(llm._client, openai.OpenAI)

    cursor = FakeCursor(_ai_game(), last_move_row=E4_ROW)
    sessions_ops.ai_turn(_db(cursor), socketio, "sess0001")

    expected = rank_moves(chess.Board(AFTER_E4))[0][0]
    assert [m["uci"] for m in socketio.events("move")] == [expected]
    assert llm._client.calls == 1
    with pytest.raises(pytest.fail.Exception):
        llm._client.check()
    llm._client.calls = 0
    llm._client.check()


# --- G8: no LLM error text that can hold the URL reaches the API ------------

class _Raising:
    def __init__(self, error):
        self.error = error
        self.max_retries = 3
        self.chat = self
        self.completions = self
        self.with_raw_response = self

    def create(self, **_kwargs):
        raise self.error


def _sentinel_request():
    return httpx.Request("POST", SENTINEL_URL)


def _both_paths(monkeypatch, error):
    """The text each path raises: the move path, then explain."""
    monkeypatch.setattr(llm, "LLM_BACKOFF_BASE", 0.0)
    monkeypatch.setattr(llm.time, "sleep", lambda _s: None)
    texts = []
    with pytest.raises(Exception) as move_err:
        llm.pick_move_with_llm("go", START_FEN, CANDIDATES,
                               _client_override=_Raising(error),
                               _sleeper=lambda _s: None)
    texts.append((type(move_err.value), str(move_err.value)))
    monkeypatch.setattr(llm, "_client", _Raising(error))
    with pytest.raises(Exception) as explain_err:
        llm.explain_move_with_llm("go", START_FEN, "", "e2e4", "e4")
    texts.append((type(explain_err.value), str(explain_err.value)))
    return texts


def test_g8_an_unexpected_error_passes_on_only_its_type_name(monkeypatch):
    texts = _both_paths(monkeypatch, RuntimeError(f"boom {SENTINEL_URL}"))
    assert texts == [(ValueError, "unexpected RuntimeError")] * 2
    assert sum(text.count("sentinel") for _t, text in texts) == 0


def test_g8_a_status_error_passes_on_only_its_type_name(monkeypatch):
    error = APIStatusError(
        f"boom {SENTINEL_URL}",
        response=httpx.Response(502, request=_sentinel_request()), body=None)
    texts = _both_paths(monkeypatch, error)
    assert texts == [(TimeoutError, "APIStatusError")] * 2
    assert sum(text.count("sentinel") for _t, text in texts) == 0


# --- R4 (guard): the SDK's own transport texts hold no URL ------------------

@pytest.mark.parametrize("make", [
    lambda: APIConnectionError(request=_sentinel_request()),
    lambda: APITimeoutError(request=_sentinel_request()),
], ids=["APIConnectionError", "APITimeoutError"])
def test_r4_transport_error_text_holds_no_url(monkeypatch, make):
    texts = _both_paths(monkeypatch, make())
    assert [t for t, _text in texts] == [TimeoutError, TimeoutError]
    assert sum(text.count("sentinel") for _t, text in texts) == 0


# --- R1 (guard): no completion_tokens_details keeps reasoning_tokens NULL ---

def test_r1_missing_reasoning_tokens_stay_null():
    log = llm.CallLog("s", 1, START_FEN, "t", CANDIDATES, None)
    usage = SimpleNamespace(prompt_tokens=120, completion_tokens=30,
                            completion_tokens_details=None)
    log.add_attempt(1, "ok", 0.0, usage=usage)
    row = log.attempt_rows[0]
    assert row["reasoning_tokens"] is None
    assert row["prompt_tokens"] == 120
    assert row["completion_tokens"] == 30

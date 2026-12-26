"""G1, G2 and R1, plans/homeserver-qwen.md: the AI talks to the shared Qwen.

G1: `llm` reads its OpenAI-compatible endpoint, key and model from the
environment, with defaults for the shared llama.cpp server, and keeps no Groq
names. Each case imports llm in a fresh process, so the import-time read runs
once per case, and prints only booleans.

G2: every call sends only `reasoning_effort` in `extra_body`. llama.cpp answers
HTTP 500 to Groq's `reasoning_format: "hidden"` (measured 2026-12-25).

R1: llama.cpp reports no `completion_tokens_details`; the reasoning count stays
NULL, never zero.
"""
import json
import subprocess
import sys

import chess
import pytest

from controller_operations import llm
from tests.stub_bin import REPO_ROOT

BACKEND = REPO_ROOT / "backend"

PROBE = (
    "import controller_operations.llm as llm\n"
    "base = str(llm._client.base_url).rstrip('/')\n"
    "log = llm.CallLog('s', 1, 'f', 't', [], None)\n"
    "print(json.dumps({\n"
    "  'base_url': getattr(llm, 'LLM_BASE_URL', None),\n"
    "  'client_base': base,\n"
    "  'model': llm.LLM_MODEL,\n"
    "  'effort': llm.LLM_REASONING_EFFORT,\n"
    "  'record_effort': log.call_record()['reasoning_effort'],\n"
    "  'key_is_placeholder': llm._client.api_key == 'not-needed',\n"
    "  'key_is_sentinel': llm._client.api_key == 'K_SENTINEL',\n"
    "  'max_tokens': llm.LLM_MAX_TOKENS,\n"
    "  'timeout': llm._client.timeout,\n"
    "  'groq_names': [n for n in ('GROQ_API_KEY', 'GROQ_BASE_URL', '_read_groq_key')\n"
    "                 if hasattr(llm, n)],\n"
    "}))\n"
)


def _import_llm(tmp_path, env):
    # No inherited LLM_*, OPENAI_API_KEY or proxy settings: only what each case sets.
    full = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), **env}
    result = subprocess.run(
        [sys.executable, "-c", "import json\n" + PROBE], cwd=BACKEND, env=full,
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_g1_defaults_point_at_the_shared_llm(tmp_path):
    got = _import_llm(tmp_path, {})
    assert got["base_url"] == "http://127.0.0.1:8080/v1"
    assert got["client_base"] == "http://127.0.0.1:8080/v1"
    assert got["model"] == "qwen4-35b-a3b"
    assert got["effort"] == "off"
    assert got["key_is_placeholder"] is True
    assert got["max_tokens"] == 400
    assert got["timeout"] == 30


def test_g1_an_empty_key_becomes_the_placeholder(tmp_path):
    got = _import_llm(tmp_path, {"LLM_API_KEY": ""})
    assert got["key_is_placeholder"] is True


def test_g1_url_and_key_come_from_the_environment(tmp_path):
    got = _import_llm(tmp_path, {"LLM_BASE_URL": "http://llm:8080/v1",
                                 "LLM_API_KEY": "K_SENTINEL"})
    assert got["base_url"] == "http://llm:8080/v1"
    assert got["client_base"] == "http://llm:8080/v1"
    assert got["key_is_sentinel"] is True
    assert got["key_is_placeholder"] is False


def test_g1_reasoning_effort_is_configurable_and_recorded(tmp_path):
    got = _import_llm(tmp_path, {"LLM_REASONING_EFFORT": "high"})
    assert got["effort"] == "high"
    assert got["record_effort"] == "high"


def test_g1_no_groq_names_remain(tmp_path):
    got = _import_llm(tmp_path, {})
    assert got["groq_names"] == []


# --- G2: the request body llama.cpp accepts ----------------------------------

class _RawResponse:
    def __init__(self, content):
        self.retries_taken = 0
        self._content = content

    def parse(self):
        msg = type("M", (), {"content": self._content})()
        choice = type("C", (), {"message": msg})()
        return type("R", (), {"choices": [choice], "usage": None})()


class _Recorder:
    def __init__(self, content):
        self.content = content
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return _RawResponse(self.content)

    @property
    def with_raw_response(self):
        return self

    @property
    def completions(self):
        return self

    @property
    def chat(self):
        return self


@pytest.fixture
def pinned(monkeypatch):
    # An exported LLM_* must not decide this gate; G1 proves the defaults.
    monkeypatch.setattr(llm, "LLM_MODEL", "qwen4-35b-a3b")
    monkeypatch.setattr(llm, "LLM_MAX_TOKENS", 400)
    monkeypatch.setattr(llm, "LLM_REASONING_EFFORT", "off")


def _assert_body(kwargs):
    assert kwargs["extra_body"] == {"reasoning_effort": "off"}
    assert len(kwargs["extra_body"]) == 1
    assert kwargs["max_tokens"] == 400
    assert kwargs["model"] == "qwen4-35b-a3b"


START = chess.Board().fen()
CANDS = [("e2e4", "e4"), ("d2d4", "d4")]


def test_g2_move_call_body(pinned):
    fake = _Recorder(json.dumps({"uci": "e2e4", "tone_summary": "eager"}))
    llm.pick_move_with_llm("go", START, CANDS, _client_override=fake,
                           _sleeper=lambda s: None)
    assert len(fake.calls) == 1
    _assert_body(fake.calls[0])


def test_g2_ai_move_call_body(pinned):
    fake = _Recorder(json.dumps({"uci": "d2d4", "tone_summary": "calm",
                                 "say": "hi", "chat_summary": "said hi"}))
    llm.pick_ai_move_with_llm("calm", START, CANDS, _client_override=fake,
                              _sleeper=lambda s: None)
    assert len(fake.calls) == 1
    _assert_body(fake.calls[0])


def test_g2_explain_call_body(pinned, monkeypatch):
    fake = _Recorder(json.dumps({"intent": "an intent", "rationale": "a why"}))
    monkeypatch.setattr(llm, "_client", fake)
    llm.explain_move_with_llm("go", START, "", "e2e4", "e4")
    assert len(fake.calls) == 1
    _assert_body(fake.calls[0])


# --- R1: no completion_tokens_details -> reasoning_tokens NULL ---------------

def test_r1_missing_token_details_stay_null():
    log = llm.CallLog("s", 1, START, "go", CANDS, None)
    usage = type("U", (), {"prompt_tokens": 97, "completion_tokens": 9,
                           "completion_tokens_details": None})()
    log.add_attempt(1, "ok", log._started_at, usage=usage)
    row = log.attempt_rows[0]
    assert row["reasoning_tokens"] is None
    assert row["prompt_tokens"] == 97
    assert row["completion_tokens"] == 9


# --- R6, plans/per-app-llm-network.md: the key on a 401 ----------------------

class _AttemptLog:
    def __init__(self):
        self.attempts = []
        self.finished = []

    def add_attempt(self, attempt, outcome, started, **kwargs):
        self.attempts.append({"attempt": attempt, "outcome": outcome, **kwargs})

    def finish(self, outcome, **kwargs):
        self.finished.append(outcome)


def test_r6_key_goes_only_in_the_auth_header(pinned):
    """The real SDK sends the key as a Bearer header, and a 401 keeps it out
    of `error_detail` and the raised error. The body is ours (llama-server's
    real one is assumed keyless), so this guards only the SDK echoing it."""
    import httpx
    from openai import OpenAI

    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        return httpx.Response(401, json={"error": {
            "code": 401, "message": "Invalid API Key",
            "type": "authentication_error"}})

    client = OpenAI(api_key="K_SENTINEL", base_url="http://llm:8080/v1",
                    max_retries=0,
                    http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    log = _AttemptLog()
    with pytest.raises(TimeoutError) as err:
        llm._pick_move_from_messages("sys", "user", CANDS, {"e2e4", "d2d4"},
                                     log=log, client=client,
                                     sleeper=lambda s: None)
    assert seen == ["Bearer K_SENTINEL"]
    assert len(log.attempts) == 1
    assert log.attempts[0]["outcome"] == "transport"
    assert log.attempts[0]["status_code"] == 401
    assert log.finished == ["transport"]
    assert "K_SENTINEL" not in log.attempts[0]["error_detail"]
    assert "K_SENTINEL" not in str(err.value)

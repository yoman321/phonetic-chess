"""plans/ai-chat-voice.md, gates G1-G7 (fast tier, fakes only).

The AI's chat bubble is a short casual line from the same call that picks its
move, or its mood word when the model gave none. A human's `say` keeps its own
prompt. Every gate fakes `llm._client` or patches both entry points, so none
can reach Groq, before or after the change.
"""
import ast
import json
import os
import pathlib
import sys

import chess
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import benchmark_support as bench          # noqa: E402
from controller_operations import llm, sessions_ops  # noqa: E402
from controller_operations.engine import rank_moves  # noqa: E402
from tests.conftest import FakeCursor, FakeSocketIO, fake_session_row  # noqa: E402
from tests.test_notation_tolerant_moves import EXPECTED_PROMPT  # noqa: E402
from tests.test_single_player_ai import (  # noqa: E402
    AFTER_E4,
    AI_TOKEN,
    E4_ROW,
    SIX_MOODS,
    _ai_game,
    _db,
    _moves_insert,
    _statements,
)

LINE = "Ha, straight down the middle. Fine, I'll meet you there."
MOVE_KEYS = {
    "fen", "pgn", "status", "ply", "uci", "san", "evalCp",
    "text", "tone_summary", "priorTone",
}
CASES = bench.cases()


def _reply(uci="e7e5", say=..., tone="t"):
    body = {"uci": uci, "tone_summary": tone}
    if say is not ...:
        body["say"] = say
    return json.dumps(body)


def _provider(monkeypatch, replies):
    fake = bench.FakeProvider(replies)
    monkeypatch.setattr(llm, "_client", fake)
    monkeypatch.setattr(llm, "LLM_BACKOFF_BASE", 0.0)
    monkeypatch.setattr(llm, "LLM_MAX_RETRIES", 3)
    return fake


def _run_ai_turn(monkeypatch, replies):
    provider = _provider(monkeypatch, replies)
    socketio = FakeSocketIO()
    cursor = FakeCursor(_ai_game(), last_move_row=E4_ROW)
    sessions_ops.ai_turn(_db(cursor), socketio, "sess0001")
    return provider, socketio, cursor


def _mood(provider):
    return json.loads(provider.messages(0)[1])["MSG"]


def _only_move(socketio):
    moves = socketio.events("move")
    assert len(moves) == 1
    return moves[0]


# --- G1: the line goes to the chat, and only there --------------------------

def test_g1_the_line_is_the_chat_text_and_is_stored_nowhere_else(monkeypatch):
    reply = _reply(say=LINE)
    provider, socketio, cursor = _run_ai_turn(monkeypatch, [reply])

    assert len(provider.calls) == 1
    mood = _mood(provider)
    assert mood in SIX_MOODS

    move = _only_move(socketio)
    assert move["text"] == LINE
    assert set(move) == MOVE_KEYS
    assert len(move) == 10

    params = _moves_insert(cursor)
    assert params[5] == mood            # player_text
    assert params[6] == AFTER_E4        # pre_move_fen
    assert params[7] == "eager"         # prior_tone

    calls = _statements(cursor, "INSERT INTO llm_calls (")
    assert len(calls) == 1
    assert calls[0][1][7] == mood       # player_text
    attempts = _statements(cursor, "INSERT INTO llm_call_attempts")
    assert len(attempts) == 1
    assert attempts[0][1][6] == reply   # raw_content, verbatim

    for _sql, p in _statements(cursor, "INSERT INTO moves") + calls:
        assert all(LINE not in str(value) for value in p)

    for call in provider.calls:
        for message in call["messages"]:
            assert AI_TOKEN not in message["content"]
            assert "ai:" not in message["content"]


# --- G2: the line is cleaned before it is sent -------------------------------

def test_g2_the_line_is_cleaned_and_capped_before_it_is_sent(monkeypatch):
    _p, socketio, _c = _run_ai_turn(monkeypatch, [_reply(say='  "Well,\n   well."  ')])
    assert _only_move(socketio)["text"] == "Well, well."

    _p, socketio, _c = _run_ai_turn(monkeypatch, [_reply(say="so " * 100)])
    text = _only_move(socketio)["text"]
    assert len(text) <= 140
    assert text.endswith("…")
    assert text[-2] != " "


# --- G3: _clean_say, by table -------------------------------------------------

def test_g3_clean_say_table():
    assert llm.AI_SAY_MAX_CHARS == 140
    for value in (None, 42, ["hi"], "", "   ", '""'):
        assert llm._clean_say(value) is None, value
    assert llm._clean_say("  Nice   one,\n friend. ") == "Nice one, friend."
    assert llm._clean_say("“Well played.”") == "Well played."
    assert llm._clean_say("a" * 140) == "a" * 140
    assert llm._clean_say("a" * 141) == "a" * 139 + "…"
    assert len(llm._clean_say("a" * 141)) == 140
    assert len(llm._clean_say("x" * 300)) == 140

    source = "word " * 60
    result = llm._clean_say(source)
    assert len(result) <= 140
    assert result.endswith("…")
    kept = result[:-1]
    assert source.startswith(kept)
    assert kept.endswith("word")


# --- G4: no usable line: the mood, one call, no retry -----------------------

@pytest.mark.parametrize("say", [..., "", "   ", None, 42, ["hi"]],
                         ids=["missing", "empty", "blank", "null", "int", "list"])
def test_g4_no_usable_line_shows_the_mood_without_a_retry(monkeypatch, say):
    provider, socketio, _c = _run_ai_turn(monkeypatch, [_reply(say=say)])

    assert '"say"' in provider.messages(0)[0]
    assert len(provider.calls) == 1
    retrying = [e for e in socketio.events("thinking") if e.get("status") == "retrying"]
    assert len(retrying) == 0
    move = _only_move(socketio)
    assert move["text"] == _mood(provider)
    assert move["uci"] == "e7e5"


# --- G5: the retry cap holds -------------------------------------------------

def test_g5a_a_late_legal_answer_with_no_line_shows_the_mood(monkeypatch):
    replies = [_reply(uci="e2e5", say="Nice try."), "not json", _reply(say="")]
    provider, socketio, _c = _run_ai_turn(monkeypatch, replies)

    assert '"say"' in provider.messages(0)[0]
    assert len(provider.calls) == 3
    move = _only_move(socketio)
    assert move["text"] == _mood(provider)
    assert move["uci"] == "e7e5"


def test_g5b_three_bad_answers_end_in_the_quiet_fallback(monkeypatch):
    replies = [_reply(uci="e2e5", say="gotcha")] * 3
    provider, socketio, cursor = _run_ai_turn(monkeypatch, replies)

    assert '"say"' in provider.messages(0)[0]
    assert len(provider.calls) == 3
    move = _only_move(socketio)
    assert move["uci"] == rank_moves(chess.Board(AFTER_E4))[0][0]
    assert "text" not in move
    assert _moves_insert(cursor)[4:8] == (None, None, None, None)
    assert _statements(cursor, "INSERT INTO llm_call") == []
    assert all("gotcha" not in json.dumps(p) for _e, p, _to in socketio.emits)


# --- G6: the two paths stay apart --------------------------------------------

def _spies(monkeypatch, human_answer, ai_answer):
    human, ai = [], []

    def _human(*args, **kwargs):
        human.append((args, kwargs))
        return human_answer

    def _ai(*args, **kwargs):
        ai.append((args, kwargs))
        return ai_answer

    monkeypatch.setattr(sessions_ops, "pick_move_with_llm", _human)
    monkeypatch.setattr(sessions_ops, "pick_ai_move_with_llm", _ai)
    return human, ai


def test_g6_ai_turn_and_say_move_use_their_own_entry_points(monkeypatch):
    human, ai = _spies(monkeypatch, ("e7e5", "a tone"), ("e7e5", "a tone", "hi"))
    cursor = FakeCursor(_ai_game(), last_move_row=E4_ROW)
    sessions_ops.ai_turn(_db(cursor), FakeSocketIO(), "sess0001")
    assert len(ai) == 1
    assert len(human) == 0

    human, ai = _spies(monkeypatch, ("e2e4", "eager"), ("e2e4", "eager", "hi"))
    socketio = FakeSocketIO()
    sessions_ops.say_move(
        _db(FakeCursor(fake_session_row())), socketio, "sess0001", "attack", "wtok"
    )
    assert len(human) == 1
    assert len(ai) == 0
    assert _only_move(socketio)["text"] == "attack"


# --- G7: the AI prompt -------------------------------------------------------

def _candidates(case):
    return [(uci, san) for uci, san in case["candidates"]]


def _last_move(case):
    if case["last_move"] is None:
        return None
    return (case["last_move"]["uci"], case["last_move"]["san"])


def test_g7_the_mood_map_is_shared_and_real():
    assert llm._MOOD_MAP.startswith("MAP:")
    assert "SHIFT:" in llm._MOOD_MAP
    assert llm._MOOD_MAP in EXPECTED_PROMPT[0]


def test_g7_the_ai_prompt_for_every_case_and_mood():
    assert len(CASES) == 20
    for case in CASES:
        args = (case["fen"], _candidates(case), case["prior_tone"], _last_move(case))
        for mood in SIX_MOODS:
            human_system, human_user = llm.build_move_prompt(mood, *args)
            system, user = llm.build_ai_move_prompt(mood, *args)
            parsed = json.loads(user)
            assert set(parsed) == set(json.loads(human_user))
            assert len(parsed) == 6
            assert parsed["MSG"] == mood
            for needle in ('"say"', '"uci"', '"tone_summary"',
                           "No moves, squares or notation", "No orders"):
                assert needle in system, (case["id"], mood, needle)
            assert llm._MOOD_MAP and llm._MOOD_MAP in system
            assert llm._MOOD_MAP in human_system
            assert '"say"' not in human_system
            for word in ("intent", "rationale"):
                assert word not in system and word not in user


def test_g7_pick_ai_move_sends_exactly_the_builders_bytes(monkeypatch):
    provider = _provider(monkeypatch, "")
    for index, case in enumerate(CASES):
        mood = SIX_MOODS[index % len(SIX_MOODS)]
        first = case["candidates"][0][0]
        provider.reply = _reply(uci=first, say="hi")
        args = (case["fen"], _candidates(case), case["prior_tone"], _last_move(case))
        legal = {m.uci() for m in chess.Board(case["fen"]).legal_moves}

        result = llm.pick_ai_move_with_llm(mood, *args, valid_ucis=legal)

        assert result == (first, "t", "hi"), case["id"]
        assert provider.messages() == llm.build_ai_move_prompt(mood, *args)
        assert provider.calls[-1]["max_tokens"] == llm.LLM_MAX_TOKENS
        if "LLM_MAX_TOKENS" not in os.environ:
            assert provider.calls[-1]["max_tokens"] == 400
    assert len(provider.calls) == 20

    # No prompt text of its own: every byte comes from build_ai_move_prompt.
    tree = ast.parse(pathlib.Path(llm.__file__).read_text(encoding="utf-8"))
    func = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "pick_ai_move_with_llm"
    )
    body = [n for n in func.body if not (
        isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
    )]
    for node in body:
        for child in ast.walk(node):
            assert not isinstance(child, ast.JoinedStr)
            if isinstance(child, ast.Constant) and isinstance(child.value, str):
                assert len(child.value) <= 60

"""plans/single-player-ai.md, gates G1-G10 (fast tier, fakes only).

The AI holds a colour through a server-held token that starts with `ai:`. It
moves in a background task after the human's move commits, plays in one mood
per game, from the session id, and falls back to the first move of `rank_moves` when the LLM
fails. No gate reaches Groq.
"""
import hashlib
import json
import time
import urllib.error

import chess
import pytest

from controller_operations import llm, sessions_ops
from controller_operations.engine import rank_moves
from controller_operations.errors import ApiError
from controller_operations.helpers import AI_TOKEN_PREFIX
from tests.conftest import (
    START_FEN,
    FakeConnection,
    FakeCursor,
    FakeSocketIO,
    fake_session_row,
    op_db,
)

AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
# White to move, and Qh5 (d1h5) mates.
WHITE_MATES_IN_ONE = "rnbqkbnr/ppppp2p/8/5pp1/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 3"
AI_TOKEN = AI_TOKEN_PREFIX + "x" * 32
E4_ROW = {"ply": 1, "uci": "e2e4", "san": "e4", "tone_summary": "eager",
          "player_text": None}
SIX_MOODS = ("aggressive", "bold", "cautious", "sad", "confident", "playful")


def expected_mood(sid):
    """The game's one mood, computed here so the code never grades itself."""
    return SIX_MOODS[int(hashlib.sha256(sid.encode("utf-8")).hexdigest(), 16) % 6]


class _CreateCursor(FakeCursor):
    """Answers `INSERT INTO sessions ... RETURNING`, which FakeCursor does not."""

    def execute(self, sql, params=None):
        super().execute(sql, params)
        if " ".join(sql.split()).startswith("INSERT INTO sessions"):
            self._result = {"id": params[0], "fen": params[1],
                            "status": "active", "created_at": None}


class _IdleCursor(FakeCursor):
    def execute(self, sql, params=None):
        super().execute(sql, params)
        if "AS idle" in " ".join(sql.split()):
            self._result = {"idle": True}


def _db(cursor):
    return op_db(FakeConnection(cursor))


def _statements(cursor, prefix):
    return [(sql, params) for sql, params in cursor.executed if sql.startswith(prefix)]


def _session_insert_columns(cursor):
    """Map the one `INSERT INTO sessions` statement's columns to its values."""
    inserts = _statements(cursor, "INSERT INTO sessions")
    assert len(inserts) == 1
    sql, params = inserts[0]
    columns = [c.strip() for c in sql.split("(", 1)[1].split(")", 1)[0].split(",")]
    return dict(zip(columns, params))


def _moves_insert(cursor):
    inserts = _statements(cursor, "INSERT INTO moves")
    assert len(inserts) == 1
    return inserts[0][1]


def _ai_game(**overrides):
    """Human white (`wtok`), AI black, by default at the AI's turn after 1.e4."""
    row = fake_session_row(fen=AFTER_E4, black_token=AI_TOKEN)
    row.update(overrides)
    return row


def _recording_llm(monkeypatch, answer=("e7e5", "a tone")):
    calls = []

    def _fake(*args, **kwargs):
        calls.append((args, kwargs))
        return answer

    monkeypatch.setattr(sessions_ops, "pick_move_with_llm", _fake)
    return calls


def _human_path_spy(monkeypatch):
    """Records any AI-turn call into the human's entry point, then raises.

    The raise alone proves nothing: ai_turn's `except Exception` swallows it
    and plays the fallback. So the test asserts this list stays empty. It also
    keeps an AI turn off the real client while the gates are red.
    """
    calls = []

    def _spy(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("ai_turn reached pick_move_with_llm")

    monkeypatch.setattr(sessions_ops, "pick_move_with_llm", _spy)
    return calls


def _recording_ai_llm(monkeypatch, answer=("e7e5", "a tone", "a line", None)):
    calls = []

    def _fake(*args, **kwargs):
        calls.append((args, kwargs))
        return answer

    monkeypatch.setattr(sessions_ops, "pick_ai_move_with_llm", _fake)
    return calls, _human_path_spy(monkeypatch)


def _assert_balanced(socketio, side):
    events = socketio.events("thinking")
    assert len(events) >= 1
    assert events[0]["on"] is True and events[0]["side"] == side
    assert [e["on"] for e in events].count(False) == 1
    assert events[-1]["on"] is False


# --- G1, G2: creating a game ------------------------------------------------

def test_g1_create_ai_game_puts_an_ai_token_in_the_other_colour(socketio):
    cursor = _CreateCursor(None)
    out = sessions_ops.create_session(_db(cursor), "white", "ai")

    cols = _session_insert_columns(cursor)
    assert cols["white_token"] == out["playerToken"]
    assert cols["black_token"].startswith("ai:")
    assert len(cols["black_token"]) == 35
    assert out["aiColor"] == "black"
    assert [v for v in out.values() if isinstance(v, str) and v.startswith("ai:")] == []
    assert socketio.tasks == []

    cursor = _CreateCursor(None)
    out = sessions_ops.create_session(_db(cursor), "black", "ai")
    cols = _session_insert_columns(cursor)
    assert cols["black_token"] == out["playerToken"]
    assert cols["white_token"].startswith("ai:")
    assert out["aiColor"] == "white"


def test_g2_unknown_opponent_is_refused_and_none_keeps_two_players():
    cursor = _CreateCursor(None)
    with pytest.raises(ApiError) as excinfo:
        sessions_ops.create_session(_db(cursor), "white", "robot")
    assert (excinfo.value.code, excinfo.value.status) == ("bad_opponent", 400)
    assert _statements(cursor, "INSERT") == []

    cursor = _CreateCursor(None)
    out = sessions_ops.create_session(_db(cursor), "white", None)
    cols = _session_insert_columns(cursor)
    assert cols["white_token"] == out["playerToken"]
    assert cols["black_token"] is None
    assert out["aiColor"] is None


# --- G3, G4: a human move schedules the AI ----------------------------------

def test_g3_make_move_schedules_an_ai_turn_only_in_a_live_ai_game(no_llm):
    socketio = FakeSocketIO()
    db = _db(FakeCursor(_ai_game(fen=START_FEN)))
    sessions_ops.make_move(db, socketio, "sess0001", "e2e4", "wtok")
    assert socketio.tasks == [(sessions_ops._ai_turn_task, (db, socketio, "sess0001"), {})]
    assert len(socketio.events("move")) == 1
    assert len(no_llm) == 0

    # A two-player game.
    socketio = FakeSocketIO()
    sessions_ops.make_move(
        _db(FakeCursor(fake_session_row())), socketio, "sess0001", "e2e4", "wtok"
    )
    assert len(socketio.events("move")) == 1
    assert socketio.tasks == []

    # A move that ends the game.
    socketio = FakeSocketIO()
    out = sessions_ops.make_move(
        _db(FakeCursor(_ai_game(fen=WHITE_MATES_IN_ONE))),
        socketio, "sess0001", "d1h5", "wtok",
    )
    assert out["status"] == "white_won"
    assert socketio.tasks == []


def test_g4_say_move_schedules_an_ai_turn_only_in_an_ai_game(monkeypatch):
    calls = _recording_llm(monkeypatch, answer=("e2e4", "eager"))
    socketio = FakeSocketIO()
    db = _db(FakeCursor(_ai_game(fen=START_FEN)))
    sessions_ops.say_move(db, socketio, "sess0001", "attack", "wtok")
    assert len(calls) == 1
    assert socketio.tasks == [(sessions_ops._ai_turn_task, (db, socketio, "sess0001"), {})]

    # A two-player game.
    socketio = FakeSocketIO()
    sessions_ops.say_move(
        _db(FakeCursor(fake_session_row())), socketio, "sess0001", "attack", "wtok"
    )
    assert len(calls) == 2
    assert socketio.tasks == []


# --- G5: the AI's turn ------------------------------------------------------

def test_g5_ai_turn_plays_one_llm_move_with_the_games_mood(socketio, monkeypatch):
    assert tuple(sessions_ops.AI_MOODS) == SIX_MOODS
    calls, human_calls = _recording_ai_llm(monkeypatch)
    cursor = FakeCursor(_ai_game(), last_move_row=E4_ROW)

    sessions_ops.ai_turn(_db(cursor), socketio, "sess0001")

    assert human_calls == []
    assert len(calls) == 1
    args, kwargs = calls[0]
    mood = args[0]
    assert mood == expected_mood("sess0001")
    assert len(kwargs["valid_ucis"]) == 20

    moves = socketio.events("move")
    assert len(moves) == 1
    assert moves[0]["ply"] == 2
    assert moves[0]["uci"] == "e7e5"
    assert moves[0]["text"] == "a line"

    params = _moves_insert(cursor)
    assert params[5] == mood            # player_text
    assert params[6] == AFTER_E4        # pre_move_fen
    _assert_balanced(socketio, "black")


# --- G6, G7: the fallback ---------------------------------------------------

def _failing_llm(error):
    def _fake(*_args, log=None, **_kwargs):
        if log is not None:
            log.add_attempt(1, "transport", time.monotonic())
            log.finish("transport")
        raise error
    return _fake


@pytest.mark.parametrize("error", [
    urllib.error.URLError("groq down"),
    ValueError("llm returned invalid uci"),
    RuntimeError("AuthenticationError"),
], ids=["URLError", "ValueError", "RuntimeError"])
def test_g6_a_failed_llm_call_plays_the_first_ranked_legal_move(
    socketio, monkeypatch, error
):
    monkeypatch.setattr(sessions_ops, "pick_ai_move_with_llm", _failing_llm(error))
    human_calls = _human_path_spy(monkeypatch)
    cursor = FakeCursor(_ai_game(), last_move_row=E4_ROW)
    board = chess.Board(AFTER_E4)
    expected = rank_moves(board)[0][0]

    sessions_ops.ai_turn(_db(cursor), socketio, "sess0001")

    assert human_calls == []
    moves = socketio.events("move")
    assert len(moves) == 1
    assert moves[0]["uci"] == expected
    assert moves[0]["uci"] in {m.uci() for m in board.legal_moves}
    assert moves[0].get("text") is None

    params = _moves_insert(cursor)
    assert params[2] == expected
    assert params[4:8] == (None, None, None, None)
    assert _statements(cursor, "INSERT INTO llm_call") == []
    _assert_balanced(socketio, "black")


class _IllegalEveryTime:
    """Stands in for the OpenAI client and answers an illegal move each time."""

    def __init__(self):
        self.calls = 0
        self.chat = self
        self.completions = self
        self.with_raw_response = self
        self.max_retries = 3

    def create(self, **_kwargs):
        self.calls += 1
        return self

    retries_taken = 0
    usage = None

    def parse(self):
        return self

    @property
    def choices(self):
        message = type("M", (), {"content": json.dumps(
            {"uci": "e2e5", "tone_summary": "wild"})})
        return [type("C", (), {"message": message})]


def test_g7_the_real_retry_loop_ends_in_the_fallback(socketio, monkeypatch):
    client = _IllegalEveryTime()
    monkeypatch.setattr(llm, "_client", client)
    monkeypatch.setattr(llm, "LLM_BACKOFF_BASE", 0.0)
    monkeypatch.setattr(llm, "LLM_MAX_RETRIES", 3)
    cursor = FakeCursor(_ai_game(), last_move_row=E4_ROW)

    sessions_ops.ai_turn(_db(cursor), socketio, "sess0001")

    assert client.calls == 3
    expected = rank_moves(chess.Board(AFTER_E4))[0][0]
    assert [m["uci"] for m in socketio.events("move")] == [expected]
    assert _moves_insert(cursor)[2] == expected
    assert all("e2e5" not in (p or ()) for _s, p in _statements(cursor, "INSERT"))


# --- G8: when the AI does nothing -------------------------------------------

NO_OP_ROWS = [
    ("game_over", _ai_game(status="white_won")),
    ("humans_turn", _ai_game(fen=START_FEN)),
    ("two_player", fake_session_row(fen=AFTER_E4)),
    ("missing_row", None),
]


@pytest.mark.parametrize("case", NO_OP_ROWS, ids=[c[0] for c in NO_OP_ROWS])
def test_g8_ai_turn_does_nothing_unless_it_is_the_ais_turn(
    case, monkeypatch
):
    _name, row = case
    calls, human_calls = _recording_ai_llm(monkeypatch)

    # Positive control: the same setup at the AI's turn does act, so a stub
    # that does nothing cannot pass the no-op half below.
    control_socket = FakeSocketIO()
    control = FakeCursor(_ai_game(), last_move_row=E4_ROW)
    sessions_ops.ai_turn(_db(control), control_socket, "sess0001")
    assert len(calls) == 1
    assert len(_statements(control, "INSERT INTO moves")) == 1
    assert len(control_socket.events("move")) == 1

    socket = FakeSocketIO()
    cursor = FakeCursor(row, last_move_row=E4_ROW)
    sessions_ops.ai_turn(_db(cursor), socket, "sess0001")
    assert len(calls) == 1
    assert human_calls == []
    assert _statements(cursor, "INSERT") == []
    assert _statements(cursor, "UPDATE") == []
    assert socket.emits == []


# --- G9: the nudge ----------------------------------------------------------

def test_g9_nudge_at_the_ais_turn_schedules_one_task(socketio):
    db = _db(FakeCursor(_ai_game()))
    assert sessions_ops.request_ai_turn(db, socketio, "sess0001", "wtok") == {"scheduled": True}
    assert socketio.tasks == [(sessions_ops._ai_turn_task, (db, socketio, "sess0001"), {})]


def test_g9_nudge_at_the_humans_turn_schedules_nothing(socketio):
    db = _db(FakeCursor(_ai_game(fen=START_FEN)))
    assert sessions_ops.request_ai_turn(db, socketio, "sess0001", "wtok") == {"scheduled": False}
    assert socketio.tasks == []


NUDGE_ERRORS = [
    ("missing_token", 401, FakeCursor(_ai_game()), None),
    ("not_found", 404, FakeCursor(None), "wtok"),
    ("game_ended", 410, _IdleCursor(_ai_game()), "wtok"),
    ("not_ai_game", 409, FakeCursor(fake_session_row(fen=AFTER_E4)), "wtok"),
    ("not_a_player", 403, FakeCursor(_ai_game()), "somebody-else"),
]


@pytest.mark.parametrize("case", NUDGE_ERRORS, ids=[c[0] for c in NUDGE_ERRORS])
def test_g9_nudge_errors(case, socketio):
    code, status, cursor, token = case
    with pytest.raises(ApiError) as excinfo:
        sessions_ops.request_ai_turn(_db(cursor), socketio, "sess0001", token)
    assert (excinfo.value.code, excinfo.value.status) == (code, status)
    assert socketio.tasks == []


# --- G10: game_over ---------------------------------------------------------

def test_g10_make_move_on_a_finished_game_is_a_409(socketio, no_llm):
    db = _db(FakeCursor(fake_session_row(status="white_won")))
    with pytest.raises(ApiError) as excinfo:
        sessions_ops.make_move(db, socketio, "sess0001", "e2e4", "wtok")
    assert (excinfo.value.code, excinfo.value.status) == ("game_over", 409)
    assert excinfo.value.to_payload()["game_status"] == "white_won"


def test_g10_say_move_on_a_finished_game_is_a_409(socketio, no_llm):
    db = _db(FakeCursor(fake_session_row(status="white_won")))
    with pytest.raises(ApiError) as excinfo:
        sessions_ops.say_move(db, socketio, "sess0001", "attack", "wtok")
    assert (excinfo.value.code, excinfo.value.status) == ("game_over", 409)
    assert excinfo.value.to_payload()["game_status"] == "white_won"

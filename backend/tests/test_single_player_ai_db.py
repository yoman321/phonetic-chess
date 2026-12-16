"""plans/single-player-ai.md, gates G11-G14 (integration tier, real Postgres).

The AI seat is a server-held `ai:` token. These gates check what the real
routes, the real row lock and the real socket ack do with it.
"""
import contextlib
import threading
import time

import chess
import pytest
from flask_socketio import SocketIOTestClient

from controller_operations import sessions_ops
from controller_operations.helpers import AI_TOKEN_PREFIX
from tests.conftest import RUN_ID, FakeSocketIO, Latch
from tests.test_single_player_ai import _human_path_spy

pytestmark = pytest.mark.integration

AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
PAST_THE_WINDOW = 7200          # conftest pins IDLE_TTL_SECONDS to 3600


@pytest.fixture
def cleanup(pgdb):
    sids = []
    yield sids
    for sid in sids:
        with pgdb.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE id = %s", (sid,))
            cur.execute("DELETE FROM llm_calls WHERE session_id = %s", (sid,))


def _create(app_module, cleanup, **body):
    response = app_module.app.test_client().post("/sessions", json=body)
    assert response.status_code == 201
    out = response.get_json()
    cleanup.append(out["id"])
    return out


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def test_g11_nobody_can_join_the_ais_seat(app_module, cleanup):
    game = _create(app_module, cleanup, color="white", opponent="ai")

    response = app_module.app.test_client().post(
        f"/sessions/{game['id']}/join", json={"playerToken": None}
    )
    assert response.status_code == 409
    assert response.get_json()["error"] == "session_full"


def test_g12_the_summary_names_the_ai_colour_and_never_a_token(app_module, cleanup):
    game = _create(app_module, cleanup, color="white", opponent="ai")

    body = app_module.app.test_client().get(f"/sessions/{game['id']}").get_json()
    assert body["ai_color"] == "black"
    assert body["both_joined"] is True
    strings = list(_strings(body))
    assert [s for s in strings if s.startswith("ai:")] == []
    assert game["playerToken"] not in strings

    friend = _create(app_module, cleanup, color="white")
    body = app_module.app.test_client().get(f"/sessions/{friend['id']}").get_json()
    assert "ai_color" in body and body["ai_color"] is None


def _waiting_on_a_row_lock(pgdb):
    with pgdb.cursor() as cur:
        cur.execute(
            "SELECT count(*) AS n FROM pg_stat_activity "
            "WHERE wait_event_type = 'Lock' AND query LIKE '%%FOR NO KEY UPDATE%%'"
        )
        return cur.fetchone()["n"]


def test_g13_two_concurrent_ai_turns_play_one_move(app_module, pgdb, cleanup, monkeypatch):
    sid = f"ai-race-{RUN_ID}"
    with pgdb.cursor() as cur:
        cur.execute(
            "INSERT INTO sessions (id, fen, white_token, black_token) "
            "VALUES (%s, %s, %s, %s)",
            (sid, AFTER_E4, f"w-{sid}", AI_TOKEN_PREFIX + "x" * 32),
        )
    cleanup.append(sid)

    latch = Latch()
    calls = []

    def _parked(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            latch.wait_here()
        return ("e7e5", "a tone", None, None)

    monkeypatch.setattr(sessions_ops, "pick_ai_move_with_llm", _parked)
    human_calls = _human_path_spy(monkeypatch)
    errors = []

    def _run():
        try:
            sessions_ops.ai_turn(app_module.db.connect, FakeSocketIO(), sid)
        except Exception as exc:          # noqa: BLE001 - reported below
            errors.append(exc)

    first = threading.Thread(target=_run)
    first.start()
    latch.await_parked()

    second = threading.Thread(target=_run)
    second.start()
    deadline = time.monotonic() + 5
    while _waiting_on_a_row_lock(pgdb) == 0 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _waiting_on_a_row_lock(pgdb) == 1, "the second turn never waited on the row"

    latch.release.set()
    first.join(timeout=10)
    second.join(timeout=10)

    assert errors == []
    assert human_calls == []
    assert len(calls) == 1
    with pgdb.cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM moves WHERE session_id = %s", (sid,))
        assert cur.fetchone()["n"] == 1
        cur.execute("SELECT fen FROM sessions WHERE id = %s", (sid,))
        fen = cur.fetchone()["fen"]
    board = chess.Board(AFTER_E4)
    board.push_uci("e7e5")
    assert fen == board.fen()


@contextlib.contextmanager
def _socket(app_module):
    client = SocketIOTestClient(app_module.app, app_module.socketio)
    client.get_received()
    try:
        yield client
    finally:
        if client.is_connected():
            client.disconnect()


def test_g14_join_session_acks_true_when_admitted_and_false_when_idle(
    app_module, pgdb, make_session
):
    live = make_session("ack-live")["sid"]
    idle = make_session("ack-idle")["sid"]
    with pgdb.cursor() as cur:
        cur.execute(
            "UPDATE sessions SET created_at = NOW() - make_interval(secs => %s) "
            "WHERE id = %s",
            (PAST_THE_WINDOW, idle),
        )

    with _socket(app_module) as client:
        assert client.emit("join_session", {"sessionId": live}, callback=True) is True
    with _socket(app_module) as client:
        assert client.emit("join_session", {"sessionId": idle}, callback=True) is False

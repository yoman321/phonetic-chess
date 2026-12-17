"""G1 and R1-R4, plans/ci-free-port.md: backend/scripts/testdb.sh against stubs.

With TESTDB_PORT=auto, Docker picks a free host port for the throwaway test
database and the script prints one TEST_DATABASE_URL line for CI's
$GITHUB_ENV. Without it, everything stays on 127.0.0.1:55432 as before.
"""
import pytest

from tests.stub_bin import REPO_ROOT, StubBin

TESTDB = REPO_ROOT / "backend" / "scripts" / "testdb.sh"
B = str((REPO_ROOT / "backend").resolve())

VERSION = "docker version"
BUILD = f"docker build -q -t phonetic-chess-testdb -f {B}/db.Dockerfile {B}"
RM = "docker rm -f pc-test-db"
READY = "docker exec pc-test-db pg_isready -U phonetic -d phonetic_chess"
PORT = "docker port pc-test-db 5432/tcp"
URL_LINE = ("TEST_DATABASE_URL=postgresql://phonetic:phonetic@127.0.0.1:49153"
            "/phonetic_chess\n")
LOCAL_STUBS = ["initdb", "pg_ctl", "psql", "createdb", "pg_isready"]


def RUN(p):
    return (f"docker run --rm -d --name pc-test-db -p {p} -e POSTGRES_USER=phonetic"
            " -e POSTGRES_PASSWORD=phonetic -e POSTGRES_DB=phonetic_chess"
            " phonetic-chess-testdb")


@pytest.fixture
def stubs(tmp_path):
    assert TESTDB.is_file(), f"missing {TESTDB}"
    s = StubBin(tmp_path)
    s.add("sleep")
    s.add("docker", r'''
case "$1" in
  version) exit "${DOCKER_VERSION_RC:-0}" ;;
  run) exit "$(pick run "${RUN_RC:-0}")" ;;
  port) printf '%b\n' "${PORT_OUT-127.0.0.1:49153}"; exit "${PORT_RC:-0}" ;;
esac
exit 0''')
    return s


def _up(stubs, **env):
    env = {k: v for k, v in env.items() if v is not None}
    return stubs.run(["sh", str(TESTDB), "up"], env=env)


def _docker_calls(stubs):
    return stubs.calls("docker ")


# --- G1: TESTDB_PORT=auto ---------------------------------------------------

def test_auto_lets_docker_pick_the_port_and_prints_the_url(stubs):
    result = _up(stubs, TESTDB_PORT="auto")
    assert result.returncode == 0, result.stderr
    assert result.stdout == URL_LINE
    assert result.stderr == "testdb.sh: test database on 127.0.0.1:49153\n"
    assert _docker_calls(stubs) == [
        VERSION, BUILD, RM, RUN("127.0.0.1::5432"), READY, PORT]
    assert not any("55432" in ln for ln in stubs.calls())


def test_auto_retries_docker_run_up_to_three_times(stubs):
    result = _up(stubs, TESTDB_PORT="auto", RUN_RC="3 3 0")
    assert result.returncode == 0, result.stderr
    assert result.stdout == URL_LINE
    tries = [ln for ln in _docker_calls(stubs) if ln in (RM, RUN("127.0.0.1::5432"))]
    assert tries == [RM, RUN("127.0.0.1::5432")] * 3
    assert len(stubs.calls(PORT)) == 1


def test_auto_gives_up_after_three_failed_runs(stubs):
    result = _up(stubs, TESTDB_PORT="auto", RUN_RC="3")
    assert result.returncode == 1
    assert result.stdout == ""
    assert "docker run failed 3 times" in result.stderr
    assert len(stubs.calls("docker run")) == 3
    assert stubs.calls("docker exec") == []
    assert stubs.calls(PORT) == []


@pytest.mark.parametrize("port_out", [
    "", r"127.0.0.1:49153\n[::1]:49153", "0.0.0.0:49153", "127.0.0.1:0",
    "127.0.0.1:70000", "127.0.0.1:4915a", "127.0.0.1:" + "9" * 25,
], ids=["empty", "two-lines", "all-addresses", "zero", "too-big", "letters",
        "too-long"])
def test_auto_rejects_any_port_answer_but_one_local_line(stubs, port_out):
    result = _up(stubs, TESTDB_PORT="auto", PORT_OUT=port_out)
    assert result.returncode == 1
    assert result.stdout == ""
    assert "could not read the test database port" in result.stderr


def test_auto_port_command_failing_prints_nothing(stubs):
    result = _up(stubs, TESTDB_PORT="auto", PORT_RC="3")
    assert result.returncode != 0
    assert result.stdout == ""


def test_auto_without_docker_never_falls_back_to_initdb(stubs):
    for name in LOCAL_STUBS:
        stubs.add(name)
    result = _up(stubs, TESTDB_PORT="auto", DOCKER_VERSION_RC="1")
    assert result.returncode == 1
    assert "TESTDB_PORT=auto needs Docker" in result.stderr
    for name in LOCAL_STUBS:
        assert stubs.calls(f"{name} ") == [] and stubs.calls(name) == [], name


@pytest.mark.parametrize("value", ["55433", "Auto", "auto "])
def test_any_other_testdb_port_value_exits_2_before_any_call(stubs, value):
    result = _up(stubs, TESTDB_PORT=value)
    assert result.returncode == 2
    assert stubs.calls() == []
    assert "TESTDB_PORT must be empty or auto" in result.stderr


# --- Regression checks: they pass before the work and must still pass -------

@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_r1_default_up_stays_on_55432(stubs, value):
    result = _up(stubs, TESTDB_PORT=value)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert _docker_calls(stubs) == [
        VERSION, BUILD, RM, RUN("127.0.0.1:55432:5432"), READY]


def test_r2_initdb_fallback_stays_on_55432(stubs, tmp_path):
    for name in ["initdb", "pg_ctl", "createdb", "pg_isready"]:
        stubs.add(name)
    stubs.add("psql", "echo 1")
    tmp = tmp_path / "t"
    tmp.mkdir()
    result = _up(stubs, DOCKER_VERSION_RC="1", TMPDIR=str(tmp))
    assert result.returncode == 0, result.stderr
    d = f"{tmp}/pc-test-db"
    assert stubs.calls("pg_ctl ") == [
        f"pg_ctl -D {d} -o -p 55432 -k {d} -c listen_addresses=127.0.0.1"
        f" -l {d}/server.log -w start"]


@pytest.mark.parametrize("value", [None, "auto", "55433"],
                         ids=["unset", "auto", "bad"])
def test_r3_down_ignores_testdb_port(stubs, value):
    env = {"TESTDB_PORT": value} if value is not None else {}
    result = stubs.run(["sh", str(TESTDB), "down"], env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert _docker_calls(stubs) == [VERSION, RM]


def test_r4_failed_build_prints_nothing(stubs):
    result = _up(stubs, TESTDB_PORT="auto", FAIL_MATCH=BUILD)
    assert result.returncode != 0
    assert result.stdout == ""
    assert stubs.calls("docker run") == []

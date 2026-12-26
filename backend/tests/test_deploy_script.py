"""G2, plans/ci-cd.md, and G3, plans/llm-tailscale.md: scripts/deploy.sh on the
box, run against stubs.

It rebuilds and restarts the compose stack for one tested commit, applies
schema.sql, and checks the site answers. It stops at the first failure, makes
no AWS call (no LLM key exists), never touches backend/.env or the root .env,
and never prints a secret.
"""
import re
import shutil

import pytest

from tests.stub_bin import REPO_ROOT, StubBin, assert_no_secret, script_lines

DEPLOY = REPO_ROOT / "scripts" / "deploy.sh"
SHA = "a" * 40
OTHER_SHA = "b" * 40
SECRET = "ENV_FILE_SENTINEL"
OVERRIDE = "docker-compose.yml:docker-compose.prod.yml"

STEP_REV = "git rev-parse HEAD"
STEP_BUILD = "docker compose build"
STEP_DB = "docker compose up -d --no-recreate db"
PG_READY = "docker compose exec -T db pg_isready -U phonetic -d phonetic_chess"
STEP_SCHEMA = ("docker compose exec -T db psql -U phonetic -d phonetic_chess"
               " -v ON_ERROR_STOP=1 -q -f -")
STEP_UP = "docker compose up -d"
STEP_HEALTH = ("curl -s -o /dev/null -w %{http_code} --max-time 5"
               " http://127.0.0.1:8080/api/sessions/deploy-healthcheck")
PS = "docker compose ps"

HAPPY_ORDER = [STEP_REV, STEP_BUILD, STEP_DB, PG_READY, STEP_SCHEMA, STEP_UP,
               STEP_HEALTH]
STEPS = [STEP_REV, STEP_BUILD, STEP_DB, STEP_SCHEMA, STEP_UP]


@pytest.fixture
def box(tmp_path):
    assert DEPLOY.is_file(), f"missing {DEPLOY}"
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "backend").mkdir()
    shutil.copy(DEPLOY, repo / "scripts" / "deploy.sh")
    (repo / "backend" / "schema.sql").write_text(
        "CREATE TABLE IF NOT EXISTS t (id int);\n-- schema bytes\n")
    env_file = repo / "backend" / ".env"
    env_file.write_text(f"LLM_MODEL={SECRET}\n")
    root_env = repo / ".env"
    root_env.write_text(f"LLM_BASE_URL=https://{SECRET}.invalid/v1\n")

    stubs = StubBin(tmp_path)
    stubs.add("aws")
    stubs.add("git", 'case "$*" in "rev-parse HEAD") echo "$HEAD_SHA";; esac')
    stubs.add("docker", r'''
printf '%s\n' "${COMPOSE_FILE:-}" >> "$STUB_STATE/compose-env"
case "$*" in
  *pg_isready*) exit "$(pick pg "${PG_READY_RC:-0}")";;
  *psql*) cat > "$STUB_STATE/psql-stdin";;
esac''')
    stubs.add("curl", 'printf %s "$(pick curl "${CURL_CODES:-404}")"')
    stubs.add("sleep")
    stubs.add("id", 'echo "${ID_U:-1000}"')
    stubs.add("stat", 'echo ec2-user')
    stubs.add("sudo", 'shift 3; exec "$@"')
    return {"repo": repo, "stubs": stubs,
            "env_files": {f: (f.read_bytes(), f.stat().st_mtime_ns)
                          for f in (env_file, root_env)}}


def _run(box, *args, **env):
    env.setdefault("HEAD_SHA", SHA)
    env = {k: v for k, v in env.items() if v is not None}
    argv = ["sh", "scripts/deploy.sh", *args] if args else ["sh", "scripts/deploy.sh"]
    result = box["stubs"].run(argv, env=env, cwd=box["repo"])
    _check_never_leaks(box, result)
    return result


def _check_never_leaks(box, result):
    assert_no_secret(result, SECRET)
    for f, (data, mtime) in box["env_files"].items():
        assert f.read_bytes() == data
        assert f.stat().st_mtime_ns == mtime
    for line in box["stubs"].calls():
        assert ".env" not in line, line


def _steps(box):
    return [ln for ln in box["stubs"].calls()
            if ln.startswith(("git ", "aws ", "docker ", "curl ", "sudo "))]


def _compose_env(box):
    f = box["stubs"].state / "compose-env"
    return f.read_text().splitlines() if f.exists() else []


def test_happy_path_runs_every_step_in_order(box):
    result = _run(box, SHA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _steps(box) == HAPPY_ORDER
    assert len(_steps(box)) == 7
    assert len(box["stubs"].calls(PG_READY)) == 1
    assert len(box["stubs"].calls("curl ")) == 1
    psql_stdin = (box["stubs"].state / "psql-stdin").read_text()
    assert psql_stdin == (box["repo"] / "backend" / "schema.sql").read_text()


@pytest.mark.parametrize("failing", STEPS)
def test_stops_at_the_first_failing_step(box, failing):
    result = _run(box, SHA, FAIL_MATCH=failing)
    assert result.returncode != 0
    ran = _steps(box)
    assert failing in ran
    later = HAPPY_ORDER[HAPPY_ORDER.index(failing) + 1:]
    for step in later:
        assert step not in ran[ran.index(failing) + 1:], step


def test_database_never_ready_gives_up_after_30_tries(box):
    result = _run(box, SHA, PG_READY_RC="1")
    assert result.returncode == 1
    assert len(box["stubs"].calls(PG_READY)) == 30
    assert not box["stubs"].calls(STEP_SCHEMA)


def test_health_check_never_404_fails_after_30_tries(box):
    result = _run(box, SHA, CURL_CODES="502")
    assert result.returncode == 1
    assert len(box["stubs"].calls("curl ")) == 30
    assert len(box["stubs"].calls(PS)) == 1
    assert "health check failed" in result.stdout


def test_health_check_passes_once_backend_answers(box):
    result = _run(box, SHA, CURL_CODES="502 502 404")
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(box["stubs"].calls("curl ")) == 3


@pytest.mark.parametrize("args", [(), ("notasha",)], ids=["no-arg", "bad-arg"])
def test_bad_argument_exits_2_before_any_call(box, args):
    result = _run(box, *args)
    assert result.returncode == 2
    assert _steps(box) == []


def test_head_not_the_tested_commit_exits_2_before_docker(box):
    result = _run(box, SHA, HEAD_SHA=OTHER_SHA)
    assert result.returncode == 2
    assert box["stubs"].calls("git rev-parse HEAD")
    assert box["stubs"].calls("docker ") == []


def test_as_root_git_runs_as_the_repo_owner(box):
    result = _run(box, SHA, ID_U="0")
    assert result.returncode == 0, result.stdout + result.stderr
    sudo = box["stubs"].calls("sudo ")
    assert sudo == ["sudo -u ec2-user -H git rev-parse HEAD"]
    assert not any("docker" in ln for ln in sudo)


@pytest.mark.parametrize("needle", [
    "set -x", "printenv", "compose config", "compose logs", ".env",
    "fetch", "merge",
])
def test_script_text_never_traces_or_reads_env(needle):
    assert DEPLOY.is_file(), f"missing {DEPLOY}"
    text = "\n".join(script_lines(DEPLOY))
    assert not re.search(re.escape(needle), text), needle


# --- G3, plans/llm-tailscale.md: no key, no AWS call ------------------------

def test_g3_no_aws_call_no_recreate_and_every_compose_call_sees_the_override(box):
    result = _run(box, SHA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert box["stubs"].calls("aws") == []
    assert [ln for ln in box["stubs"].calls() if "--force-recreate" in ln] == []
    docker_calls = box["stubs"].calls("docker ")
    records = _compose_env(box)
    assert len(records) == len(docker_calls) > 0
    assert set(records) == {OVERRIDE}


@pytest.mark.parametrize("needle", [
    "aws ", "GROQ", "get-parameter", "--force-recreate", "recreate-pending",
    "tmpfs", ".env", "LLM_BASE_URL",
])
def test_g3_script_text_holds_no_key_path(needle):
    assert DEPLOY.is_file(), f"missing {DEPLOY}"
    text = "\n".join(script_lines(DEPLOY))
    assert text.count(needle) == 0, needle
    assert text.count("docker compose up -d --no-recreate db") == 1

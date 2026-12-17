"""G2, plans/ci-cd.md, and G1, plans/param-store-secrets.md: scripts/deploy.sh
on the box, run against stubs.

It reads GROQ_API_KEY from Parameter Store into a 0600 file on tmpfs, rebuilds
and restarts the compose stack for one tested commit, applies schema.sql, and
checks the site answers. It stops at the first failure, never touches
backend/.env and never prints a secret.
"""
import os
import re
import stat as stat_mod
import shutil

import pytest

from tests.stub_bin import REPO_ROOT, StubBin, assert_no_secret, script_lines

DEPLOY = REPO_ROOT / "scripts" / "deploy.sh"
SHA = "a" * 40
OTHER_SHA = "b" * 40
SECRET = "gsk_SENTINEL"
PSTORE_SECRET = "gsk_PSTORE_SENTINEL"
REGION = "us-east-1"
OVERRIDE = "docker-compose.yml:docker-compose.prod.yml"

STEP_AWS = ("aws ssm get-parameter --name /phonetic-chess/GROQ_API_KEY"
            " --with-decryption --query Parameter.Value --output text"
            f" --region {REGION}")

STEP_REV = "git rev-parse HEAD"
STEP_BUILD = "docker compose build"
STEP_DB = "docker compose up -d --no-recreate db"
PG_READY = "docker compose exec -T db pg_isready -U phonetic -d phonetic_chess"
STEP_SCHEMA = ("docker compose exec -T db psql -U phonetic -d phonetic_chess"
               " -v ON_ERROR_STOP=1 -q -f -")
STEP_UP = "docker compose up -d"
STEP_RECREATE = "docker compose up -d --no-deps --force-recreate backend frontend"
STEP_HEALTH = ("curl -s -o /dev/null -w %{http_code} --max-time 5"
               " http://127.0.0.1:8080/api/sessions/deploy-healthcheck")
PS = "docker compose ps"

# HAPPY_ORDER: the key on the box is already the one in Parameter Store.
# HAPPY_ORDER_FIRST: no key file yet (the fixture's default), so the deploy
# also recreates backend and frontend (plans/key-change-restart.md).
HAPPY_ORDER = [STEP_REV, STEP_AWS, STEP_BUILD, STEP_DB, PG_READY, STEP_SCHEMA, STEP_UP,
               STEP_HEALTH]
HAPPY_ORDER_FIRST = [STEP_REV, STEP_AWS, STEP_BUILD, STEP_DB, PG_READY, STEP_SCHEMA,
                     STEP_UP, STEP_RECREATE, STEP_HEALTH]
STEPS = [STEP_REV, STEP_AWS, STEP_BUILD, STEP_DB, STEP_SCHEMA, STEP_UP, STEP_RECREATE]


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
    env_file.write_text(f"GROQ_API_KEY={SECRET}\n")

    stubs = StubBin(tmp_path)
    stubs.add("aws", r'''
case "${AWS_MODE:-ok}" in
  ok) printf '%s\n' "__PSTORE__";;
  empty) printf '\n';;
  fail)
    printf '%s\n' "__PSTORE__"
    printf 'An error occurred (AccessDeniedException) when calling the GetParameter operation: __PSTORE__\n' >&2
    exit 254;;
esac'''.replace("__PSTORE__", PSTORE_SECRET))
    stubs.add("git", 'case "$*" in "rev-parse HEAD") echo "$HEAD_SHA";; esac')
    stubs.add("docker", r'''
if [ -n "${GROQ_SECRET_FILE:-}" ] && [ -f "$GROQ_SECRET_FILE" ]; then seen=yes; else seen=no; fi
printf '%s|%s|%s\n' "${COMPOSE_FILE:-}" "${GROQ_SECRET_FILE:-}" "$seen" >> "$STUB_STATE/compose-env"
case "$*" in
  *pg_isready*) exit "$(pick pg "${PG_READY_RC:-0}")";;
  *psql*) cat > "$STUB_STATE/psql-stdin";;
esac''')
    stubs.add("curl", 'printf %s "$(pick curl "${CURL_CODES:-404}")"')
    stubs.add("sleep")
    stubs.add("id", 'echo "${ID_U:-1000}"')
    stubs.add("stat", 'case "$1" in -f) echo "${FS_TYPE:-tmpfs}";; *) echo ec2-user;; esac')
    stubs.add("sudo", 'shift 3; exec "$@"')
    stat = env_file.stat()
    secret_dir = tmp_path / "run" / "phonetic-chess"
    return {"repo": repo, "stubs": stubs, "env_file": env_file,
            "env_before": (env_file.read_bytes(), stat.st_mtime_ns),
            "secret_dir": secret_dir}


def _run(box, *args, **env):
    env.setdefault("HEAD_SHA", SHA)
    env.setdefault("AWS_REGION", REGION)
    env.setdefault("DEPLOY_SECRET_DIR", str(box["secret_dir"]))
    env = {k: v for k, v in env.items() if v is not None}
    argv = ["sh", "scripts/deploy.sh", *args] if args else ["sh", "scripts/deploy.sh"]
    result = box["stubs"].run(argv, env=env, cwd=box["repo"])
    _check_never_leaks(box, result)
    return result


def _check_never_leaks(box, result):
    assert_no_secret(result, SECRET)
    assert_no_secret(result, PSTORE_SECRET)
    data, mtime = box["env_before"]
    assert box["env_file"].read_bytes() == data
    assert box["env_file"].stat().st_mtime_ns == mtime
    for line in box["stubs"].calls():
        assert ".env" not in line, line


def _steps(box):
    return [ln for ln in box["stubs"].calls()
            if ln.startswith(("git ", "aws ", "docker ", "curl ", "sudo "))]


def test_happy_path_runs_every_step_in_order(box):
    result = _run(box, SHA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _steps(box) == HAPPY_ORDER_FIRST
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
    later = HAPPY_ORDER_FIRST[HAPPY_ORDER_FIRST.index(failing) + 1:]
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


# --- G1, plans/param-store-secrets.md: the key read from Parameter Store ---

def _key_file(box):
    return box["secret_dir"] / "groq_api_key"


def _mode(path):
    return stat_mod.S_IMODE(os.stat(path).st_mode)


def _compose_env(box):
    f = box["stubs"].state / "compose-env"
    return f.read_text().splitlines() if f.exists() else []


def _old_key(box, dir_mode=0o700, file_mode=0o600):
    d = box["secret_dir"]
    d.mkdir(parents=True)
    d.chmod(dir_mode)
    _key_file(box).write_text("OLD_KEY\n")
    _key_file(box).chmod(file_mode)
    return _key_file(box).read_bytes()


def test_key_read_once_into_0600_file_every_compose_call_sees_it(box):
    result = _run(box, SHA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert box["stubs"].calls("aws ") == [STEP_AWS]
    key = _key_file(box)
    assert _mode(key) == 0o600
    assert _mode(box["secret_dir"]) == 0o700
    assert key.read_text().strip() == PSTORE_SECRET
    assert sorted(os.listdir(box["secret_dir"])) == ["groq_api_key"]
    docker_calls = box["stubs"].calls("docker ")
    records = _compose_env(box)
    assert len(records) == len(docker_calls) > 0
    assert set(records) == {f"{OVERRIDE}|{key}|yes"}


def test_loose_dir_and_old_file_are_tightened_and_replaced(box):
    _old_key(box, dir_mode=0o755, file_mode=0o644)
    result = _run(box, SHA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _mode(box["secret_dir"]) == 0o700
    assert _mode(_key_file(box)) == 0o600
    assert _key_file(box).read_text().strip() == PSTORE_SECRET


def test_failed_read_prints_only_the_error_code_and_changes_nothing(box):
    before = _old_key(box)
    result = _run(box, SHA, AWS_MODE="fail")
    assert result.returncode == 1
    assert "AccessDeniedException" in result.stdout
    assert box["stubs"].calls("docker ") == []
    assert _key_file(box).read_bytes() == before
    assert os.listdir(box["secret_dir"]) == ["groq_api_key"]


def test_empty_value_fails_before_any_compose_call(box):
    before = _old_key(box)
    result = _run(box, SHA, AWS_MODE="empty")
    assert result.returncode == 1
    assert box["stubs"].calls("docker ") == []
    assert _key_file(box).read_bytes() == before
    assert os.listdir(box["secret_dir"]) == ["groq_api_key"]


def test_secret_dir_not_on_tmpfs_fails_before_aws(box):
    result = _run(box, SHA, FS_TYPE="xfs")
    assert result.returncode == 1
    assert box["stubs"].calls("aws ") == []
    assert box["stubs"].calls("docker ") == []
    assert not box["secret_dir"].exists()


@pytest.mark.parametrize("region", [None, "us-east-1; id"],
                         ids=["unset", "injection"])
def test_bad_region_exits_2_before_any_call(box, region):
    result = _run(box, SHA, AWS_REGION=region)
    assert result.returncode == 2
    assert _steps(box) == []


def test_script_text_never_holds_the_key_in_a_variable_or_cats_it():
    assert DEPLOY.is_file(), f"missing {DEPLOY}"
    lines = script_lines(DEPLOY)
    assert [ln for ln in lines if "$(" in ln and "get-parameter" in ln] == []
    assert [ln for ln in lines
            if re.search(r"\bcat\b", ln) and "groq_api_key" in ln] == []


# --- plans/key-change-restart.md: recreate the backend when the key changes ---

PENDING = "recreate-pending"


def _pending(box):
    return box["secret_dir"] / PENDING


def _same_key(box):
    d = box["secret_dir"]
    d.mkdir(parents=True)
    d.chmod(0o700)
    _key_file(box).write_bytes(f"{PSTORE_SECRET}\n".encode())
    _key_file(box).chmod(0o600)


def _new_run(box):
    box["stubs"].log.write_text("")


def test_g1_no_old_key_recreates_once_in_order(box):
    result = _run(box, SHA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(box["stubs"].calls(STEP_RECREATE)) == 1
    assert _steps(box) == HAPPY_ORDER_FIRST
    assert not _pending(box).exists()
    assert os.listdir(box["secret_dir"]) == ["groq_api_key"]


def test_g2_changed_key_recreates_between_up_and_health_check(box):
    _old_key(box)
    result = _run(box, SHA)
    assert result.returncode == 0, result.stdout + result.stderr
    ran = _steps(box)
    assert ran.count(STEP_RECREATE) == 1
    assert ran.index(STEP_UP) < ran.index(STEP_RECREATE) < ran.index(STEP_HEALTH)
    assert len(box["stubs"].calls("curl ")) == 1
    assert result.stdout.count("deploy: the key changed") == 1


def test_g3_failed_recreate_stops_before_health_check_and_keeps_marker(box):
    result = _run(box, SHA, FAIL_MATCH=STEP_RECREATE)
    assert result.returncode == 1
    assert "deploy: backend recreate failed" in result.stdout
    assert box["stubs"].calls("curl ") == []
    assert len(box["stubs"].calls(PS)) == 1
    assert _pending(box).exists()


def test_g4_marker_survives_a_failed_build(box):
    first = _run(box, SHA, FAIL_MATCH=STEP_BUILD)
    assert first.returncode != 0
    assert box["stubs"].calls(STEP_RECREATE) == []
    _new_run(box)
    second = _run(box, SHA)
    assert second.returncode == 0, second.stdout + second.stderr
    assert len(box["stubs"].calls(STEP_RECREATE)) == 1
    assert not _pending(box).exists()


def test_g5_marker_survives_a_failed_recreate(box):
    first = _run(box, SHA, FAIL_MATCH=STEP_RECREATE)
    assert first.returncode == 1
    _new_run(box)
    second = _run(box, SHA)
    assert second.returncode == 0, second.stdout + second.stderr
    assert len(box["stubs"].calls(STEP_RECREATE)) == 1
    assert len(box["stubs"].calls("curl ")) == 1
    assert not _pending(box).exists()


def test_r1_same_key_no_marker_does_not_recreate(box):
    _same_key(box)
    result = _run(box, SHA)
    assert result.returncode == 0, result.stdout + result.stderr
    assert box["stubs"].calls(STEP_RECREATE) == []
    assert _steps(box) == HAPPY_ORDER
    assert "deploy: the key changed" not in result.stdout


def test_r2_no_line_puts_the_key_file_in_a_substitution():
    assert DEPLOY.is_file(), f"missing {DEPLOY}"
    assert [ln for ln in script_lines(DEPLOY)
            if "$(" in ln and "groq_api_key" in ln] == []

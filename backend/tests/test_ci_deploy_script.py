"""G3, plans/ci-cd.md: scripts/ci-deploy.sh on the GitHub runner, against stubs.

It checks its inputs, trades GitHub's OIDC token for the AWS role without ever
printing it, sends one SSM Run Command to the one instance, and waits for it.
The commands it sends fetch and merge the tested commit, then run the
deploy.sh that came with it.
"""
import json
import re

import pytest

from tests.stub_bin import REPO_ROOT, StubBin, assert_no_secret, script_lines

CI_DEPLOY = REPO_ROOT / "scripts" / "ci-deploy.sh"
SHA = "c" * 40
INSTANCE = "i-0123456789abcdef0"
BOX_DIR = "/home/ec2-user/phonetic-chess"
LOCK = "/run/lock/phonetic-chess-deploy.lock"
OIDC_SECRET = "OIDC_SENTINEL"
REQ_SECRET = "REQ_SENTINEL"


def expected_commands(box_dir, sha):
    return [
        "set -eu",
        f"exec 9>{LOCK}",
        "flock -n 9 || { echo 'deploy: another deploy is running'; exit 1; }",
        f"cd '{box_dir}'",
        "o=$(stat -c %U .)",
        'sudo -u "$o" -H git fetch origin main',
        f'sudo -u "$o" -H git merge --ff-only {sha}',
        f"sh scripts/deploy.sh {sha}",
    ]


@pytest.fixture
def runner(tmp_path):
    assert CI_DEPLOY.is_file(), f"missing {CI_DEPLOY}"
    stubs = StubBin(tmp_path)
    stubs.add("curl", f'printf \'{{"count":1,"value":"{OIDC_SECRET}"}}\'')
    stubs.add("sleep")
    stubs.add("aws", r'''
case "$*" in
  "ssm send-command"*)
    for a in "$@"; do
      case "$a" in *file://*) cp "${a#*file://}" "$STUB_STATE/params.json";; esac
    done
    cat "$AWS_WEB_IDENTITY_TOKEN_FILE" > "$STUB_STATE/token-seen"
    echo "11111111-2222-3333-4444-555555555555";;
  "ssm get-command-invocation"*)
    s=$(pick inv "${AWS_STATUSES:-Success}")
    case "$s" in
      NOINV) echo "An error occurred (InvocationDoesNotExist) when calling the GetCommandInvocation operation: " >&2; exit 254;;
      OTHERERR) echo "An error occurred (AccessDeniedException) when calling the GetCommandInvocation operation: no" >&2; exit 254;;
    esac
    printf '{"Status": "%s", "StandardOutputContent": "box says %s", "StandardErrorContent": "box err %s"}\n' "$s" "$s" "$s";;
esac''')
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    env = {
        "AWS_ROLE_ARN": "arn:aws:iam::123456789012:role/gh-deploy",
        "AWS_REGION": "us-east-1",
        "EC2_INSTANCE_ID": INSTANCE,
        "DEPLOY_DIR": BOX_DIR,
        "GITHUB_SHA": SHA,
        "GITHUB_RUN_ID": "42",
        "RUNNER_TEMP": str(temp),
        "ACTIONS_ID_TOKEN_REQUEST_URL": "https://token.example/oidc?api-version=2.0",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": REQ_SECRET,
    }
    return stubs, env


def _run(runner, **overrides):
    stubs, env = runner
    full = {**env, **overrides}
    full = {k: v for k, v in full.items() if v is not None}
    result = stubs.run(["sh", str(CI_DEPLOY)], env=full)
    assert_no_secret(result, OIDC_SECRET)
    assert_no_secret(result, REQ_SECRET)
    return result


def _polls(stubs):
    return stubs.calls("aws ssm get-command-invocation")


BAD_INPUTS = [
    ("AWS_ROLE_ARN", None), ("AWS_ROLE_ARN", "arn:aws:iam::12:role/x"),
    ("AWS_REGION", None), ("AWS_REGION", "us-east-1; id"),
    ("EC2_INSTANCE_ID", None), ("EC2_INSTANCE_ID", "i-xyz"),
    ("DEPLOY_DIR", None), ("DEPLOY_DIR", "/opt/x; rm -rf /"),
    ("DEPLOY_DIR", "relative/path"),
    ("GITHUB_SHA", None), ("GITHUB_SHA", "abc"),
]


@pytest.mark.parametrize("name,value", BAD_INPUTS,
                         ids=[f"{n}={v}" for n, v in BAD_INPUTS])
def test_bad_input_exits_2_before_any_call(runner, name, value):
    stubs, _env = runner
    result = _run(runner, **{name: value})
    assert result.returncode == 2
    assert stubs.calls("curl ") == []
    assert stubs.calls("aws ") == []


def test_happy_path_sends_one_command_and_waits_for_success(runner):
    stubs, _env = runner
    result = _run(runner, AWS_STATUSES="InProgress Delayed Success")
    assert result.returncode == 0, result.stdout + result.stderr

    sends = stubs.calls("aws ssm send-command")
    assert len(sends) == 1
    assert "AWS-RunShellScript" in sends[0]
    assert INSTANCE in sends[0]
    assert "--timeout-seconds 120" in sends[0]
    assert len(_polls(stubs)) == 3

    params = json.loads((stubs.state / "params.json").read_text())
    assert params == {
        "executionTimeout": ["1500"],
        "commands": expected_commands(BOX_DIR, SHA),
    }
    assert (stubs.state / "token-seen").read_text().strip() == OIDC_SECRET

    curls = stubs.calls("curl ")
    assert len(curls) == 1
    assert curls[0].endswith("audience=sts.amazonaws.com")


def test_g4_the_box_command_passes_no_region(runner):
    """G4, plans/llm-tailscale.md: deploy.sh makes no AWS call, so the box
    command carries only the sha."""
    stubs, _env = runner
    result = _run(runner)
    assert result.returncode == 0, result.stdout + result.stderr
    commands = json.loads((stubs.state / "params.json").read_text())["commands"]
    assert len(commands) == 8
    assert commands[7] == f"sh scripts/deploy.sh {SHA}"
    assert sum("AWS_REGION" in c for c in commands) == 0


@pytest.mark.parametrize("status", ["Failed", "TimedOut", "Cancelled", "Weird"])
def test_any_end_but_success_fails_and_shows_box_output(runner, status):
    stubs, _env = runner
    result = _run(runner, AWS_STATUSES=f"InProgress {status}")
    assert result.returncode == 1
    assert len(_polls(stubs)) == 2
    if status != "Weird":
        assert f"box says {status}" in result.stdout


def test_still_running_gives_up_after_180_polls(runner):
    stubs, _env = runner
    result = _run(runner, AWS_STATUSES="InProgress")
    assert result.returncode == 1
    assert len(_polls(stubs)) == 180


def test_invocation_not_yet_registered_counts_as_pending(runner):
    stubs, _env = runner
    result = _run(runner, AWS_STATUSES="NOINV Success")
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(_polls(stubs)) == 2


def test_any_other_aws_error_fails_at_once(runner):
    stubs, _env = runner
    result = _run(runner, AWS_STATUSES="OTHERERR Success")
    assert result.returncode == 1
    assert len(_polls(stubs)) == 1


@pytest.fixture
def box_lines(runner, tmp_path):
    """The SSM command lines, aimed at a temp clone with a temp lock."""
    stubs, _env = runner
    box = tmp_path / "boxrepo"
    (box / "scripts").mkdir(parents=True)
    deploy = box / "scripts" / "deploy.sh"
    deploy.write_text(
        'printf "deploy.sh %s\\n" "$*" >> "$STUB_LOG"\n')
    result = _run(runner, DEPLOY_DIR=str(box))
    assert result.returncode == 0, result.stdout + result.stderr
    params = json.loads((stubs.state / "params.json").read_text())
    lock = tmp_path / "deploy.lock"
    lines = [ln.replace(LOCK, str(lock)) for ln in params["commands"]]
    script = tmp_path / "ssm-commands.sh"
    script.write_text("\n".join(lines) + "\n")
    stubs.log.write_text("")
    stubs.add("flock")
    stubs.add("stat", "echo ec2-user")
    stubs.add("sudo", 'shift 3; exec "$@"')
    stubs.add("git")
    return stubs, script


def _box_order(stubs):
    return [ln for ln in stubs.calls()
            if ln.startswith(("flock ", "sudo ", "deploy.sh "))]


def test_box_takes_lock_then_fetches_merges_and_runs_new_deploy(box_lines):
    stubs, script = box_lines
    result = stubs.run(["sh", str(script)])
    assert result.returncode == 0, result.stdout + result.stderr
    assert _box_order(stubs) == [
        "flock -n 9",
        "sudo -u ec2-user -H git fetch origin main",
        f"sudo -u ec2-user -H git merge --ff-only {SHA}",
        f"deploy.sh {SHA}",
    ]


def test_box_failed_merge_never_reaches_deploy(box_lines):
    stubs, script = box_lines
    result = stubs.run(
        ["sh", str(script)],
        env={"FAIL_MATCH": f"sudo -u ec2-user -H git merge --ff-only {SHA}"})
    assert result.returncode != 0
    assert stubs.calls("deploy.sh") == []


def test_box_lock_held_stops_before_git(box_lines):
    stubs, script = box_lines
    result = stubs.run(["sh", str(script)], env={"FAIL_MATCH": "flock -n 9"})
    assert result.returncode != 0
    assert "another deploy is running" in result.stdout
    assert stubs.calls("sudo ") == []
    assert stubs.calls("git ") == []


@pytest.mark.parametrize("pattern", [
    r"set -x", r"printenv", r"(^|[;&|(]|\s)env(\s|$)", r"\bcat\b.*oidc-token",
])
def test_script_text_never_traces_or_prints_the_token(pattern):
    assert CI_DEPLOY.is_file(), f"missing {CI_DEPLOY}"
    for line in script_lines(CI_DEPLOY):
        assert not re.search(pattern, line), line

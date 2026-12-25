"""G1, plans/ci-cd.md, moved to G5 of plans/homeserver-qwen.md: the workflow
tests every change. It deploys nothing: homeserver's deploy-watch pulls `main`
once this is green.

No YAML library is installed, so the plan fixes the file's layout (two-space
indent, flow lists, jobs at two spaces under `jobs:`) and this reads it as
text. A reformat fails here loudly rather than passing by accident.
"""
import re

import pytest

from tests.stub_bin import REPO_ROOT

WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"

@pytest.fixture
def text():
    assert WORKFLOW.is_file(), f"missing {WORKFLOW}"
    return WORKFLOW.read_text()


def _split(text):
    """(header lines before `jobs:`, {job name: its lines})."""
    lines = text.splitlines()
    assert "jobs:" in lines
    start = lines.index("jobs:")
    jobs, current = {}, None
    for line in lines[start + 1:]:
        m = re.match(r"^  ([\w-]+):$", line)
        if m:
            current = m.group(1)
            jobs[current] = []
        elif current:
            jobs[current].append(line)
    return lines[:start], jobs


def _stripped(lines):
    return [ln.strip() for ln in lines]


def test_one_job_test(text):
    _header, jobs = _split(text)
    assert list(jobs) == ["test"]


def test_runs_on_pull_requests_and_pushes_to_main_only(text):
    header, _jobs = _split(text)
    joined = "\n".join(header)
    assert "  pull_request:\n    branches: [main]" in joined
    assert "  push:\n    branches: [main]" in joined
    assert text.count("pull_request_target") == 0


def test_top_level_permissions_read_only(text):
    header, _jobs = _split(text)
    joined = "\n".join(header)
    assert "permissions:\n  contents: read" in joined


@pytest.mark.parametrize("needle", [
    "id-token", "${{", "DEPLOY_ENABLED", "ci-deploy",
    "printenv", "compose config", "compose logs",
])
def test_no_deploy_no_credentials_no_printing(text, needle):
    # Comment lines may explain; they never run.
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    assert sum(ln.count(needle) for ln in lines) == 0


def test_every_action_is_pinned_to_a_full_sha(text):
    uses = [ln for ln in text.splitlines() if "uses:" in ln]
    assert len(uses) == 3
    for ln in uses:
        assert re.search(r"uses: [\w./-]+@[0-9a-f]{40}(\s|$)", ln), ln


@pytest.mark.parametrize("needle", [
    "aws-actions", "secrets.", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
    "set -x", "not integration",
])
def test_no_keys_no_tracing_no_test_filter(text, needle):
    assert text.count(needle) == 0


def test_no_expressions_at_all(text):
    # Script injection: `${{ }}` inside `run:` is pasted into the shell. With
    # the deploy job gone, nothing needs one.
    assert [ln for ln in text.splitlines() if "${{" in ln] == []


@pytest.mark.parametrize("needle", [
    "testdb.sh up", "pytest -q -rs --junitxml", "check_skips.py",
    "npm test", "npm run lint", "npm run build",
])
def test_test_job_runs_the_verify_commands(text, needle):
    _header, jobs = _split(text)
    assert needle in "\n".join(jobs["test"])


# --- plans/ci-free-port.md, G2: CI lets Docker pick the test database port ---

CI_TESTDB_LINE = 'run: TESTDB_PORT=auto backend/scripts/testdb.sh up >> "$GITHUB_ENV"'


def test_ci_starts_the_test_database_on_a_docker_picked_port(text):
    _header, jobs = _split(text)
    test_job = _stripped(jobs["test"])
    assert CI_TESTDB_LINE in test_job
    assert text.count("testdb.sh up") == 1
    pytest_line = next(i for i, ln in enumerate(test_job)
                       if "pytest -q -rs --junitxml" in ln)
    assert test_job.index(CI_TESTDB_LINE) < pytest_line


# R5, a regression check (plans/ci-free-port.md, amendment 7): it already
# passes, and must keep passing once CI picks its port.
@pytest.mark.parametrize("needle", ["55432", "TEST_DATABASE_URL"])
def test_ci_never_names_the_port_or_the_url(text, needle):
    assert text.count(needle) == 0

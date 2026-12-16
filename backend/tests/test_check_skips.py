"""G4, plans/ci-cd.md: CI fails when the database tier is skipped.

`backend/scripts/check_skips.py <junit.xml>` passes only when tests ran and
every skip is the live-provider test (docs/project.md, Verify).
"""
import subprocess
import sys

import pytest

from tests.stub_bin import REPO_ROOT

CHECK = REPO_ROOT / "backend" / "scripts" / "check_skips.py"
LIVE_CLASS = "tests.test_machine_readable_move_prompt_live"
LIVE_MSG = "needs a real provider and judge; set LLM_LIVE=1 and JUDGE_LIVE=1"


def _case(classname, name, skip_msg=None):
    inner = ""
    if skip_msg is not None:
        inner = f'<skipped type="pytest.skip" message="{skip_msg}">x</skipped>'
    return f'<testcase classname="{classname}" name="{name}" time="0.1">{inner}</testcase>'


def _xml(cases):
    return ('<?xml version="1.0" encoding="utf-8"?><testsuites>'
            '<testsuite name="pytest">' + "".join(cases) + "</testsuite></testsuites>")


def _ran(n):
    return [_case("tests.test_a", f"test_{i}") for i in range(n)]


def _live_skips(n, msg=LIVE_MSG):
    return [_case(LIVE_CLASS, f"test_live_{i}", msg) for i in range(n)]


def _check(tmp_path, xml_text):
    assert CHECK.is_file(), f"missing {CHECK}"
    path = tmp_path / "pytest.xml"
    if xml_text is not None:
        path.write_text(xml_text)
    return subprocess.run([sys.executable, str(CHECK), str(path)],
                          capture_output=True, text=True, timeout=30)


def test_only_allowed_skips_passes(tmp_path):
    result = _check(tmp_path, _xml(_ran(5) + _live_skips(11)))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "5 ran, 11 allowed skips" in result.stdout


def test_any_other_skip_fails_and_is_named(tmp_path):
    cases = _ran(5) + _live_skips(11) + [
        _case("tests.test_x", "test_needs_db", "Postgres not reachable")]
    result = _check(tmp_path, _xml(cases))
    assert result.returncode == 1
    assert "tests.test_x" in result.stdout + result.stderr


def test_live_class_with_another_reason_fails(tmp_path):
    cases = _ran(5) + _live_skips(1, msg="database is down")
    result = _check(tmp_path, _xml(cases))
    assert result.returncode == 1


@pytest.mark.parametrize("cases", [
    pytest.param(_live_skips(11), id="nothing-ran"),
    pytest.param([], id="no-testcase"),
])
def test_nothing_ran_fails(tmp_path, cases):
    result = _check(tmp_path, _xml(cases))
    assert result.returncode == 1


def test_missing_file_fails(tmp_path):
    result = _check(tmp_path, None)
    assert result.returncode != 0

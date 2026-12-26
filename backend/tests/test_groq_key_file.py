"""G3 and G4, plans/param-store-secrets.md.

G3: the backend reads GROQ_API_KEY from GROQ_API_KEY_FILE when it is set, and
fails loudly if that file is missing or empty. Without it, the environment
works as before (R1, R2). Each case imports llm in a fresh process, so the
import-time read runs once per case, and prints only booleans.

G4: the production-only compose override mounts the key as a secret file, and
the base compose file stays as it was.
"""
import subprocess
import sys

import pytest

from tests.stub_bin import REPO_ROOT

BACKEND = REPO_ROOT / "backend"
FILE_SECRET = "FILE_SENTINEL"
ENV_SECRET = "ENV_SENTINEL"

PROBE = (
    "import controller_operations.llm as llm\n"
    "print(llm.GROQ_API_KEY == 'FILE_SENTINEL', llm._client.api_key == 'FILE_SENTINEL',\n"
    "      llm.GROQ_API_KEY == 'ENV_SENTINEL', llm._client.api_key == 'ENV_SENTINEL',\n"
    "      llm.GROQ_API_KEY == '', llm._client.api_key == '')\n"
)


def _import_llm(tmp_path, env):
    full = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), **env}
    return subprocess.run([sys.executable, "-c", PROBE], cwd=BACKEND, env=full,
                          capture_output=True, text=True, timeout=60)


def _flags(result):
    assert result.returncode == 0, result.stderr
    return result.stdout.split()


def test_file_value_beats_env_value(tmp_path):
    key = tmp_path / "groq_api_key"
    key.write_text(f"{FILE_SECRET}\n")
    result = _import_llm(tmp_path, {"GROQ_API_KEY_FILE": str(key),
                                    "GROQ_API_KEY": ENV_SECRET})
    assert _flags(result) == ["True", "True", "False", "False", "False", "False"]


@pytest.mark.parametrize("content", [None, " \n"], ids=["missing", "blank"])
def test_missing_or_blank_file_fails_the_import(tmp_path, content):
    key = tmp_path / "groq_api_key"
    if content is not None:
        key.write_text(content)
    result = _import_llm(tmp_path, {"GROQ_API_KEY_FILE": str(key),
                                    "GROQ_API_KEY": ENV_SECRET})
    assert result.returncode != 0
    assert "GROQ_API_KEY_FILE" in result.stderr
    assert ENV_SECRET not in result.stdout + result.stderr


def test_r1_no_file_var_uses_env(tmp_path):
    result = _import_llm(tmp_path, {"GROQ_API_KEY": ENV_SECRET})
    assert _flags(result) == ["False", "False", "True", "True", "False", "False"]


def test_r2_neither_gives_empty_key(tmp_path):
    result = _import_llm(tmp_path, {})
    assert _flags(result) == ["False", "False", "False", "False", "True", "True"]


def _count(path, needle):
    return path.read_text().count(needle)


def test_g4_prod_override_mounts_the_key_as_a_secret_file():
    prod = REPO_ROOT / "docker-compose.prod.yml"
    assert prod.is_file(), f"missing {prod}"
    assert _count(prod, "GROQ_API_KEY_FILE: /run/secrets/groq_api_key") == 1
    assert _count(prod, "file: ${GROQ_SECRET_FILE:?") == 1
    assert _count(prod, "GROQ_API_KEY:") == 0
    assert _count(prod, "env_file") == 0


def test_g4_base_compose_file_has_no_secret_mount():
    base = REPO_ROOT / "docker-compose.yml"
    assert _count(base, "secrets:") == 0
    assert _count(base, "GROQ_API_KEY_FILE") == 0

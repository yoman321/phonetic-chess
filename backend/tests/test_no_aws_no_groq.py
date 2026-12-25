"""G6, plans/homeserver-qwen.md: the AWS deploy path and Groq are gone.

The app runs only on homeserver, with the shared Qwen. Code, config and docs
must not describe the retired EC2 box, its Caddy proxy, Parameter Store, the
duckdns host, the old compose files or Groq. Counted over raw text, comments
and Markdown headings included: stale names sit mostly in comments.
"""
import re

import pytest

from tests.stub_bin import REPO_ROOT

GONE = [
    "scripts/deploy.sh",
    "scripts/ci-deploy.sh",
    "backend/tests/test_deploy_script.py",
    "backend/tests/test_ci_deploy_script.py",
    "backend/tests/test_groq_key_file.py",
]

PATTERNS = [r"groq", r"parameter store", r"caddy", r"duckdns", r"docker-compose",
            r"\bec2\b", r"\baws\b", r"\bssm\b"]

FRONTEND_SKIP_DIRS = {"node_modules", "dist"}


def _scanned_files():
    files = []
    for sub in ("controller", "controller_operations", "queries", "scripts"):
        files += sorted(p for p in (REPO_ROOT / "backend" / sub).rglob("*")
                        if p.is_file() and "__pycache__" not in p.parts)
    files += sorted((REPO_ROOT / "backend").glob("*.py"))
    for p in sorted((REPO_ROOT / "frontend").rglob("*")):
        rel = p.relative_to(REPO_ROOT / "frontend")
        if not p.is_file() or FRONTEND_SKIP_DIRS & set(rel.parts):
            continue
        if p.name == "package-lock.json" or ".test." in p.name or p.suffix == ".png":
            continue
        files.append(p)
    for name in ("compose.yaml", "compose.dev.yaml", ".env.example",
                 ".github/workflows/ci.yml", "README.md", "docs/project.md",
                 "docs/architecture.md", "docs/gotchas.md"):
        files.append(REPO_ROOT / name)
    return files


def test_g6_aws_and_groq_files_are_gone():
    assert [f for f in GONE if (REPO_ROOT / f).exists()] == []


@pytest.mark.parametrize("pattern", PATTERNS)
def test_g6_no_aws_or_groq_names(pattern):
    hits = {}
    for path in _scanned_files():
        if not path.is_file():  # compose files: G3 and G4 require them
            continue
        text = path.read_text(errors="ignore")
        n = len(re.findall(pattern, text, flags=re.IGNORECASE))
        if n:
            hits[str(path.relative_to(REPO_ROOT))] = n
    assert hits == {}

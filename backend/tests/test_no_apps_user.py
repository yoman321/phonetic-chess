"""G5, G6 and G7, plans/per-app-llm-network.md: no `apps` user, no shared
`llm` network, and the approved rule text.

The `apps` service user is gone: root runs the deployed stack through
`sudo deploy-app` from /srv/stacks/phonetic-chess. The backend joins its own
network `llm-phonetic-chess`, not the shared `llm`. These files must say so,
and must not keep commands or rules for the old setup.

Raw text, and each regex runs over the whole file, so `\\s+` spans a line break.
"""
import re

import pytest

from tests.stub_bin import REPO_ROOT

FILES = [
    "compose.yaml",
    "compose.dev.yaml",
    ".env.example",
    "README.md",
    "docs/project.md",
    "docs/architecture.md",
    "docs/gotchas.md",
    "backend/controller_operations/llm.py",
    "backend/tests/test_compose_files.py",
]

# G5, case-insensitive.
APPS_PATTERNS = [
    r"/home/apps",
    r"-[ugo]\s+apps\b",
    r"apps\s+stack",
    r"apps\s+database",
    r"`apps`",
    r"checks\s+no\s+key",
]

# G6, case-sensitive. The new name has `-` after `llm`, so it is not hit.
SHARED_NET_PATTERNS = [
    r"`llm`\s+(Docker\s+)?network",
    r"\bllm\s+(Docker\s+)?network",
    r"network\s+llm\b(?!-)",
]


def _text(rel):
    path = REPO_ROOT / rel
    assert path.is_file(), f"missing {rel}"
    return path.read_text()


# --- G5 ------------------------------------------------------------------------

@pytest.mark.parametrize("pattern", APPS_PATTERNS)
def test_g5_no_apps_user_text(pattern):
    hits = {rel: len(re.findall(pattern, _text(rel), re.I)) for rel in FILES}
    assert {rel: n for rel, n in hits.items() if n} == {}


@pytest.mark.parametrize("rel", ["compose.yaml", "README.md"])
def test_g5_stack_folder_is_srv_stacks(rel):
    assert _text(rel).count("/srv/stacks/phonetic-chess") >= 1


# --- G6 ------------------------------------------------------------------------

@pytest.mark.parametrize("pattern", SHARED_NET_PATTERNS)
def test_g6_no_shared_llm_network_text(pattern):
    hits = {rel: len(re.findall(pattern, _text(rel))) for rel in FILES}
    assert {rel: n for rel, n in hits.items() if n} == {}


def test_g6_gotcha_names_the_new_network():
    text = _text("docs/gotchas.md")
    assert text.count("network llm-phonetic-chess declared as external") == 1


# --- G7 ------------------------------------------------------------------------

def _invariant_line(anchor):
    lines = _text("docs/project.md").splitlines()
    start = lines.index("## Invariants")
    section = []
    for ln in lines[start + 1:]:
        if ln.startswith("## "):
            break
        section.append(ln)
    found = [ln for ln in section if ln.startswith(anchor)]
    assert len(found) == 1, anchor
    return found[0]


@pytest.mark.parametrize("anchor, needles", [
    ("- `compose.yaml` publishes only the frontend", ["llm-phonetic-chess"]),
    ("- `compose.yaml` (the ", ["LLM_API_KEY", "${VAR:?}"]),
    ("- The repo is public.", ["/srv/stacks/phonetic-chess", "llm-phonetic-chess"]),
])
def test_g7_rule_text_is_the_approved_one(anchor, needles):
    line = _invariant_line(anchor)
    assert [n for n in needles if n not in line] == []

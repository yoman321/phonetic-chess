"""G5, plans/llm-tailscale.md: the production compose override.

The backend gets LLM_BASE_URL from the root .env on the box, through
`${LLM_BASE_URL:?...}`, so a missing value fails every compose call before any
container changes (N2). The Groq secret is gone. Raw text, comment lines
dropped: PyYAML is not a dependency.
"""
import re

from tests.stub_bin import REPO_ROOT

PROD = REPO_ROOT / "docker-compose.prod.yml"
BASE = REPO_ROOT / "docker-compose.yml"
SERVICE_KEY = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")


def _lines(path):
    return [ln for ln in path.read_text().splitlines()
            if not ln.lstrip().startswith("#")]


def _services_block(lines):
    start = lines.index("services:") + 1
    end = next((i for i in range(start, len(lines))
                if lines[i] and not lines[i][0].isspace()), len(lines))
    return lines[start:end]


def test_g5_prod_override_has_only_the_backend_and_its_llm_url():
    lines = _lines(PROD)
    block = _services_block(lines)
    services = [m.group(1) for ln in block if (m := SERVICE_KEY.match(ln))]
    assert services == ["backend"]
    text = "\n".join(lines)
    assert text.count("LLM_BASE_URL: ${LLM_BASE_URL:?") == 1
    after_backend = "\n".join(block[block.index("  backend:"):])
    assert after_backend.count("LLM_BASE_URL: ${LLM_BASE_URL:?") == 1
    for needle in ("GROQ", "secrets:", "env_file", "dns:", "extra_hosts"):
        assert text.count(needle) == 0, needle


def test_g5_base_compose_file_names_no_llm_url_dns_or_secret():
    text = "\n".join(_lines(BASE))
    for needle in ("LLM_BASE_URL", "dns:", "secrets:"):
        assert text.count(needle) == 0, needle

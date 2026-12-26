"""G7, plans/homeserver-qwen.md: secrets stay server-side.

`LLM_API_KEY` and `DB_PASSWORD` replace `GROQ_API_KEY`. They never reach the
frontend (its compose block, its source, its page), never a log call, and the
stack `.env` never enters an image. `.env.example` holds no value.
"""
import re

from tests.stub_bin import REPO_ROOT

SECRET_NAMES = ("DB_PASSWORD", "LLM_API_KEY")
LOG_SECRETS = ("DATABASE_URL", "LLM_API_KEY", "DB_PASSWORD", "api_key")
BACKEND_SKIP = {"tests", "vendor", ".venv", "__pycache__", ".pytest_cache",
                ".benchmark-results"}


def _frontend_block():
    lines = [ln for ln in (REPO_ROOT / "compose.yaml").read_text().splitlines()
             if not ln.lstrip().startswith("#")]
    start = lines.index("  frontend:")
    block = []
    for ln in lines[start + 1:]:
        if re.match(r"^  \S", ln) or re.match(r"^\S", ln):
            break
        block.append(ln)
    return "\n".join(block)


def test_g7_frontend_compose_block_has_no_secrets():
    block = _frontend_block()
    assert block.count("env_file") == 0
    for name in SECRET_NAMES:
        assert block.count(name) == 0, name


def test_g7_frontend_source_has_no_secret_names():
    files = [p for p in (REPO_ROOT / "frontend" / "src").rglob("*")
             if p.is_file() and ".test." not in p.name]
    files.append(REPO_ROOT / "frontend" / "index.html")
    hits = {str(p.relative_to(REPO_ROOT)): name for p in files
            for name in SECRET_NAMES if name in p.read_text(errors="ignore")}
    assert hits == {}


def test_g7_llm_key_is_used_only_by_the_client():
    text = (REPO_ROOT / "backend" / "controller_operations" / "llm.py").read_text()
    assert sum(1 for ln in text.splitlines() if "LLM_API_KEY" in ln) == 2
    assert text.count("api_key=LLM_API_KEY") == 1


def _calls(text, start_re):
    """The full text of each call matching start_re, up to its closing paren."""
    for m in re.finditer(start_re, text):
        i = text.index("(", m.start())
        depth = 0
        for j in range(i, len(text)):
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
                if depth == 0:
                    yield text[m.start():j + 1]
                    break


def test_g7_no_log_call_names_a_secret():
    backend = REPO_ROOT / "backend"
    hits = []
    for path in sorted(backend.rglob("*.py")):
        if BACKEND_SKIP & set(path.relative_to(backend).parts):
            continue
        text = path.read_text(errors="ignore")
        for call in _calls(text, r"\blogger\.\w+\(|\bprint\("):
            for name in LOG_SECRETS:
                if name in call:
                    hits.append((str(path.relative_to(REPO_ROOT)), name))
    assert hits == []


def test_g7_env_never_enters_the_backend_image():
    lines = (REPO_ROOT / "backend" / ".dockerignore").read_text().splitlines()
    assert ".env" in [ln.strip() for ln in lines]


def test_g7_env_example_holds_no_value():
    lines = (REPO_ROOT / ".env.example").read_text().splitlines()
    live = [ln.strip() for ln in lines
            if ln.strip() and not ln.lstrip().startswith("#")]
    # G4, plans/per-app-llm-network.md: the LLM key is required too.
    assert live == ["DB_PASSWORD=", "LLM_API_KEY="]

"""G6, plans/llm-tailscale.md: Groq is gone from the code, scripts, config and
docs. Raw text, comments included. The README may name it only in the section
that tells the admin how to retire the old key.
"""
import re

from tests.stub_bin import REPO_ROOT

RETIRE_HEADING = "#### Retiring the Groq key"
HEADING = re.compile(r"^#{1,4} ")


def _files():
    yield from (REPO_ROOT / "backend" / "controller").rglob("*.py")
    yield from (REPO_ROOT / "backend" / "controller_operations").rglob("*.py")
    yield from (REPO_ROOT / "backend").glob("*.py")
    yield from (p for p in (REPO_ROOT / "scripts").rglob("*") if p.is_file())
    yield from (p for p in (REPO_ROOT / "frontend" / "src").rglob("*") if p.is_file())
    for rel in ("docker-compose.yml", "docker-compose.prod.yml", ".env.example",
                ".github/workflows/ci.yml", "docs/project.md",
                "docs/architecture.md", "docs/gotchas.md",
                "frontend/index.html"):
        yield REPO_ROOT / rel


def test_g6_the_key_file_test_is_gone():
    assert not (REPO_ROOT / "backend" / "tests" / "test_groq_key_file.py").exists()


def test_g6_no_groq_outside_the_readme():
    hits = {}
    for path in _files():
        n = path.read_text(errors="ignore").lower().count("groq")
        if n:
            hits[str(path.relative_to(REPO_ROOT))] = n
    print(f"files with groq: {len(hits)}")
    assert hits == {}


def test_g6_readme_names_groq_only_in_the_retiring_section():
    lines = (REPO_ROOT / "README.md").read_text().splitlines()
    inside = False
    outside = 0
    for line in lines:
        if HEADING.match(line):
            inside = line.strip() == RETIRE_HEADING
        if "groq" in line.lower() and not inside:
            outside += 1
    print(f"README groq lines outside the section: {outside}")
    assert outside == 0
    assert sum(line.strip() == RETIRE_HEADING for line in lines) == 1

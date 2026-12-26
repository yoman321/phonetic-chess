"""R3, plans/homeserver-qwen.md: the repo is public, so it never says how to
reach the box.

A guard for later commits (the tree already passes it). It walks the files git
would hold, with no `git` binary, and prints only counts.

- Every IPv4 address is one of the allowed Docker-internal or loopback ones.
- No private-network name.
- No entry of PRIVACY_EXTRA_NEEDLES (comma-separated, case-insensitive). The
  admin account's user name and the SSH alias are supplied there at run time,
  on homeserver only, and never written to a file. In CI it is unset, so that
  part is checked only on homeserver.
"""
import os
import re

from tests.stub_bin import REPO_ROOT

ALLOWED_IPS = {"127.0.0.1", "0.0.0.0", "10.0.2.2", "172.17.0.2"}
IPV4 = re.compile(
    r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"
)
NETWORK_WORDS = [re.compile(r"tailscale", re.I), re.compile(r"\.ts\.net\b", re.I)]

SKIP_DIRS = {".git", "node_modules", ".venv", "dist", "__pycache__",
             ".pytest_cache", ".benchmark-results"}
# Gitignored local files: not in git, so CI and homeserver scan the same set.
SKIP_FILES = {".env", "BACKLOG.md", ".DS_Store"}
SELF = os.path.abspath(__file__)


def _files():
    for root, dirs, files in os.walk(REPO_ROOT):
        rel_root = os.path.relpath(root, REPO_ROOT)
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS
                   and os.path.join(rel_root, d) not in (".claude/worktrees",
                                                         "./.claude/worktrees")]
        for name in files:
            rel = os.path.normpath(os.path.join(rel_root, name))
            if (name in SKIP_FILES or name == ".git" or name.endswith(".png")
                    or name.endswith(".log")
                    or rel == os.path.join(".claude", "settings.local.json")):
                continue
            yield rel, os.path.join(root, name)


def _read(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()


def _needles():
    raw = os.environ.get("PRIVACY_EXTRA_NEEDLES", "")
    return [n.strip().lower() for n in raw.split(",") if n.strip()]


def test_r3_only_allowed_ip_addresses():
    bad = 0
    for rel, path in _files():
        if rel.endswith(".svg"):  # path data looks like addresses
            continue
        bad += sum(1 for ip in IPV4.findall(_read(path)) if ip not in ALLOWED_IPS)
    print(f"disallowed IPv4 matches: {bad}")
    assert bad == 0


def test_r3_no_private_network_names():
    hits = 0
    for rel, path in _files():
        if rel.startswith("plans" + os.sep) or os.path.abspath(path) == SELF:
            continue
        text = _read(path)
        hits += sum(len(p.findall(text)) for p in NETWORK_WORDS)
    print(f"private-network word matches: {hits}")
    assert hits == 0


def test_r3_no_extra_needles():
    needles = _needles()
    hits = 0
    for _rel, path in _files():
        text = _read(path).lower()
        hits += sum(text.count(n) for n in needles)
    print(f"extra needles: {len(needles)}, matches: {hits}")
    assert hits == 0

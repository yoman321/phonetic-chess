"""Fake commands for testing the deploy shell scripts (plans/ci-cd.md, G2-G3).

Each stub is a tiny sh script in <tmp>/bin. It appends "<name> <args>" to
$STUB_LOG, then runs its own body. Scripts under test run with
PATH=<tmp>/bin:/usr/bin:/bin, so a stub wins over the real command and nothing
reaches Docker, git, AWS or the network.

Shared knobs, read by every stub:
- FAIL_MATCH: a whole log line; the stub that writes it exits 3.
- pick <name> <words>: the nth call returns the nth word, the last repeats.
"""
import pathlib
import subprocess
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

_PRELUDE = r'''#!/bin/sh
line="__NAME__ $*"
printf '%s\n' "$line" >> "$STUB_LOG"
pick() {
  f="$STUB_STATE/$1.n"
  n=$(cat "$f" 2>/dev/null || echo 0)
  n=$((n + 1))
  echo "$n" > "$f"
  i=1; v=""
  for w in $2; do v=$w; [ "$i" -eq "$n" ] && break; i=$((i + 1)); done
  printf '%s' "$v"
}
if [ -n "${FAIL_MATCH:-}" ] && [ "$FAIL_MATCH" = "$line" ]; then exit 3; fi
'''


class StubBin:
    def __init__(self, tmp_path):
        self.root = pathlib.Path(tmp_path)
        self.bin = self.root / "bin"
        self.state = self.root / "stub-state"
        self.log = self.root / "stub.log"
        self.bin.mkdir()
        self.state.mkdir()
        self.log.write_text("")
        # The scripts under test call python3; use this interpreter, not
        # whatever /usr/bin holds.
        self.add("python3", f'exec "{sys.executable}" "$@"', log=False)

    def add(self, name, body="exit 0", log=True):
        prelude = _PRELUDE.replace("__NAME__", name)
        if not log:
            prelude = "#!/bin/sh\n"
        path = self.bin / name
        path.write_text(prelude + body + "\n")
        path.chmod(0o755)

    def calls(self, prefix=""):
        return [ln for ln in self.log.read_text().splitlines()
                if ln.startswith(prefix)]

    def run(self, argv, env=None, cwd=None, stdin=None):
        full_env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "STUB_LOG": str(self.log),
            "STUB_STATE": str(self.state),
            "HOME": str(self.root),
        }
        full_env.update(env or {})
        return subprocess.run(
            argv, env=full_env, cwd=cwd or self.root, input=stdin,
            capture_output=True, text=True, timeout=60,
        )


def assert_no_secret(result, secret):
    assert secret not in result.stdout, result.stdout
    assert secret not in result.stderr, result.stderr


def script_lines(path):
    """Non-comment lines of a shell script, for text scans."""
    return [ln for ln in pathlib.Path(path).read_text().splitlines()
            if not ln.lstrip().startswith("#")]


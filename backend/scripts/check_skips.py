"""Fail CI when the database tier did not run (plans/ci-cd.md, G4).

Usage: check_skips.py <pytest --junitxml file>

docs/project.md, Verify: the only allowed skip is the live-provider test.
Any other skip, or a run where nothing ran, means the suite did not really
run, and a skip is never a pass.
"""
import sys
import xml.etree.ElementTree as ET

ALLOWED_CLASS = "tests.test_machine_readable_move_prompt_live"
ALLOWED_PREFIX = "needs a real provider and judge"


def main(path):
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        print(f"check_skips: cannot read {path}: {exc}")
        return 1

    ran, allowed, bad = 0, 0, []
    for case in root.iter("testcase"):
        skipped = case.find("skipped")
        if skipped is None:
            ran += 1
            continue
        cls = case.get("classname", "")
        msg = skipped.get("message", "")
        if cls == ALLOWED_CLASS and msg.startswith(ALLOWED_PREFIX):
            allowed += 1
        else:
            bad.append(f"{cls}::{case.get('name', '')}: {msg}")

    if bad:
        print("check_skips: tests skipped that must run:")
        for line in bad:
            print(f"  {line}")
        return 1
    if ran == 0:
        print("check_skips: no test ran")
        return 1
    print(f"{ran} ran, {allowed} allowed skips")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: check_skips.py <junit.xml>")
        sys.exit(2)
    sys.exit(main(sys.argv[1]))

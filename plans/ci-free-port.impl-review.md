# ci-free-port implementation review

Gates: no test file changed after the gates commit 3faabd1 (`git diff 3faabd1 HEAD -- backend/tests/` is empty). Plan steps, docs, security, money: no miss found.

1. **low** - `backend/scripts/testdb.sh` lines 75-77. The range check is `[ "$host_port" -lt 1 ] || [ "$host_port" -gt 65535 ]` inside `if`. A value too long for the shell's integer (about 20 or more digits) makes `[` fail with "Illegal number", exit 2. Both tests are then false, so `bad_port` is skipped and the bogus port is printed into the `$GITHUB_ENV` line. Docker never prints this, and the plan's G1(c) does not cover it. Smallest fix: add a length check to the digit `case`, for example `?????[0-9]*`-style: reject `host_port` when `${#host_port}` is greater than 5.

## Decisions

1. **Applied.** `testdb.sh` now rejects a port longer than 5 digits in the digit `case`, before the range check. New case `too-long` (25 nines) in the G1(c) list was seen failing first, then passes. Verify re-run.

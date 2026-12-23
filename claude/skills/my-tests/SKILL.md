---
name: my-tests
description: Use when writing, changing, reviewing or speeding up automated tests in any repo and any language (pytest, unittest, vitest, jest, go test), when a suite is slow, hangs, is flaky, leaks into the real home folder, passes on one platform but fails or crawls on another, or before committing or opening a PR in a repo that has tests.
---

# my-tests

The standard for tests in every repo. A test is only done when it is **isolated, bounded in time, honest on every platform the repo supports and cheap to run**.

**With a TDD skill**: it decides when to write the test and that you watch it fail; this skill decides how the test is built and which command is "the suite" (the repo's fast and full commands, never a bare `pytest`/`npm test` when the repo has its own runner). Fakes replace external programs (`gh`, `git` remotes, the app), never the code under test.

## First: the repo's own rules

1. Read `tests/README.md` (or the repo's equivalent: `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md`). It wins over this skill for commands, markers, helpers and known exceptions.
2. No such file? When reviewing, report it as a finding. When editing the user's own repo, create it where the tests live (`tests/README.md`, or a `## Tests` section in `CONTRIBUTING.md`/`AGENTS.md` when there is no tests folder) from [references/readme-template.md](references/readme-template.md). In a repo with other maintainers, propose it in the PR instead. Unknown platforms: write the one you ran on, do not guess.
3. Reuse the repo's helpers (temp home, platform shell, skip helper, markers) before writing a new fixture.

**Scope**: the rules apply to the tests in your change. An existing suite that breaks them is a finding or an issue, not a rewrite, unless that is the task.

## Rules for every test

| Rule | What it means |
|---|---|
| **Own temp dir** | `tmp_path`/`tempfile.mkdtemp()` + cleanup. Never a fixed path, port, window name, the real repo or app folder. Ports: bind to 0. |
| **Home isolated** | Set HOME **and** USERPROFILE (Windows Python reads USERPROFILE); drop overrides that escape it (`XDG_*`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `GIT_CONFIG_GLOBAL`…). On Windows also point `APPDATA`/`LOCALAPPDATA` into it (tools keep config there). Build child envs from that one scrubbed env. |
| **No network, no real accounts** | A local bare repo as the remote, a fake CLI (`gh`), a loopback server on port 0; never the user's tokens, keys or `ssh-agent`. Git identity set in the test, `GIT_TERMINAL_PROMPT=0`. |
| **Deterministic** | No dependence on the clock, time zone, locale, listing order or unseeded random; never assert on elapsed time. |
| **Parallel-safe by default** | Assume other tests and another agent's suite run beside yours. A test that truly cannot gets a `serial` marker plus a comment saying why. |
| **No hangs** | `timeout=` and `stdin=DEVNULL` on every subprocess call; every `Popen` waited with a timeout in the same function. On Windows a timeout with captured pipes waits until every descendant closes them: for commands that start children, send output to a file in the temp dir. Size timeouts for a loaded machine (~5x the quiet time). |
| **Platforms** | The repo's README lists the platforms it supports. Test on each one the change can affect and say in the PR what ran where; one you cannot reach is noted as such (CI covers it when the repo has a matrix). Traps: [references/platforms.md](references/platforms.md). |
| **No silent green** | A test that does not apply on this platform is **skipped with the reason** (`skipif(..., reason=)`, `t.Skip("why")`, the repo's skip helper), never an early `return`. |
| **Production launcher and interpreter** | Run a script with the launcher, interpreter and mode production uses, passing it the script (never run as an executable: WinError 193 on Windows). Never a different shell (dash, busybox) because it is faster. A faster equivalent (Git's `bash.exe` for `sh.exe`) only behind a check that it is the same binary: [references/optimising.md](references/optimising.md). |
| **Cheap** | Few processes per test (below). Over a few seconds on the slowest supported platform → `slow` marker, so the fast subset leaves it out. |
| **Behaviour through public seams** | Test what a caller sees (return values, files written, exit code, output), not private internals. Pick the seam yourself from the code; do not stop to ask. |

## Process cost

Processes are expensive on native Windows, where MSYS (Git Bash) also emulates `fork()`. One measured example (a 16-core Windows 11 laptop, Git for Windows 2.55): ~50–150 ms per `$(...)` or pipe vs <1 ms on Linux, 8 parallel `sh` gave ~1.8x, not 8x, and a shell-heavy test (~180 processes) ran ~100x slower than on Linux. When the repo supports Windows:

- **Logic in-process**: import the module and call `main(argv)`/the function; milliseconds everywhere. Mind values frozen at import ([references/pytest.md](references/pytest.md)).
- **Real interpreter**, not wrapper scripts (`sys.executable`, not a `sh` shim that execs Python), except in the one test that checks the wrapper.
- **Fakes that do not fork**: builtins only (`read`/`printf`, not `cat`/`cp`), and they exit on their own (a fake `sleep` returns at once).
- **One run, many asserts** on the outputs of one behaviour (each new behaviour still gets its own failing test first); **a few real end-to-end tests** at the boundaries (launcher, argv quoting, exit codes, encoding).

## Running

- **Before each commit**: the fast subset (`slow` excluded), target < 60 s.
- **Before a PR**: the full suite on every supported platform the change can affect.
- **Output**: one short summary on screen, the full log in a file (`<cmd> > "$TMP/tests.log" 2>&1; tail -n 30 "$TMP/tests.log"`); read the log only for failing names.
- **Record** with the result: revision, items, skips, workers, time.

## Modes

- **Writing a test**: rules above + per-tool notes: [references/pytest.md](references/pytest.md), [references/other-runners.md](references/other-runners.md).
- **Optimising a suite or fixing a flaky test**: [references/optimising.md](references/optimising.md). Measure first.
- **Reviewing tests**: check each rule row and the process-cost list; a missing timeout, a shared path, a network call or a silent skip is a blocking finding.

## Red flags: stop and fix

- "I'll just run my own tests, the full suite is too slow" → run it, or fix its speed; never skip the gate silently.
- `HOME` set by hand without `USERPROFILE`; a path under the real `~`; a fixed `/tmp/x` or port 8080.
- `subprocess.run(...)` without `timeout=`; `time.sleep` to wait for something (poll a condition with a deadline).
- A retry plugin, a longer sleep or a raised timeout to make a flaky test pass.
- A test that passes on one platform because the code path never ran there.
- Swapping the production shell for a faster one in tests.
- A new test over a few seconds without the `slow` marker.

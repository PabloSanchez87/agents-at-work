# Tests: how to run them and the rules for new ones

Read by agents. Same rules on `personal` (WSL/Linux) and `work` (native Windows, Git Bash + Windows Python).

## Running

On native Windows `python3` is often the Microsoft Store alias ("Python was not found"): run the commands below with
`py -3` (or `python`) instead, e.g. `py -3 -I tests/run.py --fast`. Tests never launch `python3` by name: they use
`sys.executable`, and `home_env()` gives the scripts under test `MY_HERDR_PYTHON` (the same Python) and keeps
`SystemDrive`/`SystemRoot` in a minimal env, as `link.ps1`'s launchers do in real use.

| What | Command | When |
|---|---|---|
| Fast subset | `python3 -I tests/run.py --fast` | before each commit |
| Full suite | `python3 -I tests/run.py` | before a PR (`scripts/check.sh` runs it too) |
| Some tests | `python3 -I tests/run.py test_fric` or `... test_fric.TestServer.test_server_pushes_on_its_own` | while working on one component |
| One file, plain | `python3 -I -m unittest discover -s tests -p test_fric.py` | debugging with full output |

`tests/run.py` cuts each test class in pieces of up to 4 tests (`--chunk`), one process per piece, several at a time (`-j`, default below), the
classes marked `@serial` alone at the end, and stops any test that runs longer than `--limit` seconds (300
by default): it fails as `TIMEOUT` with its name, the stack where it hung goes to the log, and the rest of
its class goes on. A process that dies inside a test for another reason is reported as `CRASH` with its exit code. The screen gets one summary line, the failing tests and the path of the full log (read
the log only for the tests that failed: search their names). Exit 1 if anything failed, timed out or did
not load.

The JS mod tests need `node` (`skipUnless(shutil.which("node"), "node is not installed")`). `run.py` looks for it on
PATH, then in `$NVM_BIN` and `~/.nvm/versions/node/*/bin` (newest first; WSL agent shells only have node from nvm) and
puts it on PATH for the tests. If tests still skip because node is missing (a reason like `node is not installed`,
`node not installed` or `node or sh is not installed`; other skips that only name node, such as a `posix_only` reason, do
not count), the summary starts with `⚠` instead of `✔` and says how many, and `scripts/check.sh` does not say "All
green": a missing node is never a green run.

Default `-j`: the CPU count on Linux; on native Windows at most 8: Git Bash's `sh` is bash, whose emulated fork is
slow and does not scale, so past 8 more processes only make each test slower and the timed
`spawn-child` and `fric` tests get close to their limits. Tests run POSIX scripts with `_platform.SH` (`bash.exe --posix`, not `sh.exe`:
same binary, but far faster to start there). Measured on native Windows (32 threads, when the full suite had 1142 tests; it has about 2,200 now,
all green): `-j 4` 157 s, `-j 8` 108 s, `-j 16` 98 s, `-j 32` 109 s, with the slowest class at 49 / 78 / 160 / 406 s; `--fast`
~30 s (958 tests). Repeated runs vary with machine state (`-j 4` 153-314 s over 5 runs, `-j 8` 108-183 s over 3); `-j 8` was
never slower than `-j 4` in the same state. Earlier numbers (full suite 5-6 min at `-j 4`, no gain at `-j 8`) were taken while a
security agent hooked every process start (~0.6-2.8 s each instead of ~0.02 s); if they come back, check process start
time first (`time cmd //c exit` should be a few hundredths of a second). On WSL: `--fast` ~7 s, full suite ~40 s (it was 125 s serial). Update these numbers when they change a lot.

**One run at a time per machine.** `tests/run.py` holds a lock on `~/.cache/my-herdr/tests.lock` while it runs;
a second run (any worktree, any filter) prints `suite lock held by pid … (args: …): waiting …` and starts when the
first ends. A run that dies leaves no lock behind (it is an OS lock; the file's JSON only says who held it). Two
suites at once only made both crawl (~40 min instead of 5-6 on native Windows, and timing tests flaked).

### Reviewing a PR (both machines; it matters most on native Windows)
- **Per PR head: only the targeted tests**: the test files of what the diff touches plus their direct users
  (`python3 -I tests/run.py test_fric test_retro`). Name the sha you tested in the review.
- **One full suite per wave**, on a named sha (e.g. `origin/main` after the wave's merges, or the last PR's head),
  not one per PR.
- **Never a full suite beside working children** of yours or another suite (the lock queues suites, not agents):
  wait until they are idle or done.
- **One Bash call at a time while a suite runs**: parallel calls under that load make the PreToolUse hooks time
  out and every call is rejected.

### A change to the publish gate
`python3 -I scripts/gate_trial.py --old origin/main` (Linux or WSL, about a minute) runs some 700 random command lines with the real bash and the
real git against a throwaway remote, and compares what happened with what the gate said before: pushes to main it missed, questions
without need, and answers weaker than the old gate's. It takes a new seed each time and prints it; put that line in the PR. The suite only runs
a short one (`test_gate_trial.py`). A 0 is about new mixtures of known pieces, not about a kind of command nobody thought of.

## Rules for every test

- **Where**: one module per component, `tests/test_<component>.py`. Shared helpers only in `tests/_*.py`
  (`_home.py`, `_platform.py`, `_marks.py`; `_checkout.py` makes a small checkout to install from); import them instead of copying a fixture.
- **Parallel-safe by default**: isolate the home folder with `_home.home_env()` (HOME **and** USERPROFILE;
  `test_home_isolation.py` fails if a test sets HOME by hand); use your own temp dir (`tempfile.mkdtemp()`,
  removed in cleanup), never a fixed path, port, terminal name, or the real repo/app folder; put fake `hc`,
  `herdr-window`, `git`… in that temp dir. A test that really cannot run beside others gets `@serial`
  (`_marks.py`), with a comment saying why.
- **No hangs**: every `subprocess.run/call/check_call/check_output` has `timeout=`, and every `Popen` is
  waited with `communicate(timeout=...)` or `wait(timeout=...)` in the same function. `test_policy.py`
  fails otherwise. The runner's per-test limit is the safety net, not the plan.
- **Platform**: a test that needs POSIX runs it with `_platform.SH` (`[*SH, script, ...]`, never the script as an
  executable: on Windows that fails with WinError 193) or is skipped with `_platform.posix_only("why")`.
  Fakes (`hc`, `sleep`, `gh`…) are written with `_platform.executable(path, "#!/bin/sh\n...")`, which gives them
  the shebang of `SH`. Scripts get the real Python in `MY_HERDR_PYTHON`; only the tests that check the
  `my-python` mark use the wrapper, with plain `sh` (a canary of the `sh` on the PATH).
  Never a silent pass: if it does not apply, skip it with the reason.
- **Speed**: a class or test that takes more than a few seconds gets `@slow` (`_marks.py`), so
  `--fast` leaves it out. The summary lists the slowest classes.

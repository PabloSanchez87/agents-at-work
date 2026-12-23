# Optimising a test suite, fixing a flaky test

Goal: the same suite fast on every platform the repo supports (native Windows is usually the slow one), with no hangs and no false greens. Measure before changing anything; change one thing per measurement.

## 1. Measure

1. Run the full suite once on a quiet machine (no other suite running) and keep: wall time, items, skips, workers, revision.
2. Per-test durations: `pytest --durations=30`, `python -m unittest --durations=30` (3.12+), the repo runner's timing file, `go test -json -count=1`, `vitest --reporter=verbose`. Sum by file/class: usually a handful of files take most of the time.
3. For each slow file, find **what** it spends on: processes (`strace -f -c -e trace=execve,clone,fork,vfork` on Linux; on Windows count `$(...)`, pipes and stub calls in the path the test runs), interpreter start-ups, sleeps, network, git setup.
4. Check scaling on a workload the runner can actually spread (several files or chunks, not one file it schedules whole) at 1, 4 and 8 workers, watching CPU and wait time. Flat with idle CPU = a serialised resource (process creation under MSYS, a lock, the disk); flat with busy CPU = saturated. Linear scaling alone does not tell CPU from independent I/O waits.

## 2. Ranked fixes (best gain for least risk first)

Gains observed in one repo on one Windows machine, workload-specific: not typical values. Measure yours.

| # | Fix | Gain measured | Risk |
|---|---|---|---|
| 1 | **Native Windows: run `#!/bin/sh` scripts with Git's `usr\bin\bash.exe --posix`**, not `sh.exe` (same binary, POSIX mode), only if byte-identical, else `sh`; bash scripts with the same `bash.exe` without the flag. Keep one smoke test through the real production launcher and compare timings locally before adopting it. Stubs get the matching shebang from one helper (pytest.md). | 50–70 % of shell-heavy tests | Low |
| 2 | **Real interpreter, not wrappers**: `sys.executable` instead of a `sh` shim that execs Python; keep the shim only in the test that checks it. | 0–35 % more (most under load) | Very low |
| 3 | **Parallel runner + per-test limit**: workers per CPU (on Windows ~4 for shell-heavy suites: more only slows each test), longest first, `serial` tests alone at the end, a hung test killed with its stack in the log. | 2–4x wall time | Low |
| 4 | **Fakes without forks**: builtins only (`while IFS= read -r l; do printf '%s\n' "$l"; done < f` instead of `cat`), one multi-purpose fake instead of many. | 5–15 % in wait loops | Low |
| 5 | **Logic in-process**: move decision logic from a big shell script into an importable module; most tests call it in-process, 3–5 smoke tests run the real script. | Estimated: down to Linux scale | Medium (touches production: own issue) |
| 6 | **Fast subset**: mark slow tests, run it before each commit. | Commit loop < 60 s | None |
| 7 | **Fixture reuse**: build immutable inputs (a seed git repo) once per worker, copy per test. Only when setup shows up in the durations. | Estimated 0–10 % | Low |

## 3. What not to do, and why

- **A faster shell in tests only** (dash, busybox-w32) — *measured*: different semantics from production (`echo "C:\new"` splits in dash; 2 of 18 tests failed under dash) → false greens.
- **Python stubs called from `sh` on Windows** — *reasoned*: still fork + exec + interpreter start. A `.cmd` shim — *reasoned*: drags `cmd.exe` and changes argv parsing.
- **Copying binaries into %TEMP% to dodge the antivirus** — *measured to help (~15x), rejected for security*: it evades a control on a managed machine. Measure with the vendor's tools; exclusions are the user's/IT's call.
- **pytest-xdist instead of a working runner** — *reasoned*: same distribution, does not touch the process cost. Fine for a new pytest repo.
- **More workers on Windows for shell-heavy tests** — *measured*: throughput stays flat, each test gets slower and timed tests fail from load.

## 4. Flaky test

1. Reproduce: alone, then under load (the same file in two runs at once, or many workers), then in a loop (`pytest --count=50` with pytest-repeat, `go test -count=20 -run X`, a shell loop).
2. Find the shared thing: path, port, home, env, cwd, clock, time zone, order, a process left from an earlier test.
   Record the seed and the order of an intermittent failure (`-p randomly` seed, `--shuffle` seed, the runner's log); force real execution (`go test -count=1`, no result caches).
3. Fix the cause. Never a retry plugin (`pytest-rerunfailures`, `jest.retryTimes`), a longer sleep or a raised timeout to make it pass.
4. Quarantine only with a skip whose reason names an issue.

## 5. Done when

- Before/after full-suite time on a quiet machine, on each platform you changed.
- Two green runs in a row with caches bypassed; that catches gross flakes, not rare ones (use the loop in section 4 for those).
- The repo's README has the new commands and expected times; update them when they change a lot.

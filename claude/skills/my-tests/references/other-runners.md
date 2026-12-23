# Other runners (brief; the rules of SKILL.md apply unchanged)

| Concept | vitest | jest | go test |
|---|---|---|---|
| Temp dir | `fs.mkdtempSync(path.join(os.tmpdir(), "x-"))` + `afterEach` rm | same | `t.TempDir()` |
| Home isolated | children get an env built once from a scrubbed copy (no `XDG_*`/tool overrides) + `HOME`, `USERPROFILE`, and on Windows `APPDATA`/`LOCALAPPDATA` in the temp home; in-process `vi.stubEnv` | same env for children; in-process set and restore `process.env` in `beforeEach`/`afterEach` | `t.Setenv` for `HOME`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA` (`os.UserConfigDir`/`UserCacheDir` read them); not with `t.Parallel()`: build the child's `cmd.Env` |
| Time limits | `testTimeout`, `it(..., ms)` | `testTimeout`, `it(..., ms)` | `-timeout` bounds the whole package test binary, not one test: give each operation its own `context.WithTimeout` |
| Child process | `execFile(process.execPath, [script, ...], {timeout})`, never `exec` with a string; on Windows `.cmd`/`.bat` need `shell: true` and `timeout` kills only the direct child | same | `exec.CommandContext(ctx, ...)` + `cmd.WaitDelay` so leaked grandchildren do not hold the pipes |
| Parallel | files run in parallel (threads/forks pool) | `--maxWorkers` | `t.Parallel()` + `-parallel N` inside a package; packages in parallel (`-p N`) |
| Exclusive run | `describe.sequential` only orders tests inside a file: run exclusive tests separately with `--no-file-parallelism` | a separate run with `--runInBand` | a separate run with `-p 1 -parallel 1` |
| Slow subset | a separate project or include pattern | a separate config or `testPathIgnorePatterns` | `testing.Short()` → `go test -short` |
| Platform skip | `it.skipIf(process.platform === "win32")` | `(cond ? it.skip : it)(...)` | `t.Skip("why")` on `runtime.GOOS` |
| Durations | `--reporter=verbose` | `--verbose` | `go test -json -count=1` (bypasses the test cache) → per-test `Elapsed` |

A resource shared by separate suite invocations (two agents running the suite) still needs isolation or a cross-process lock: no runner flag covers that.

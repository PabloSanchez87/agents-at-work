# pytest / unittest notes

## Layout

- `tests/test_<component>.py`, one module per component. Shared helpers only in `tests/conftest.py` (pytest) or `tests/_*.py` modules imported explicitly (unittest); import them, never copy a fixture.
- Markers registered with strict checking, so a typo fails instead of silently selecting nothing:

  ```toml
  [tool.pytest.ini_options]
  addopts = "--strict-markers"
  markers = ["slow: over a few seconds; left out of the fast subset", "serial: cannot run beside other tests"]
  ```

## Isolation fixture

```python
import os, pytest

LEAKS = ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME",
         "CLAUDE_CONFIG_DIR", "CODEX_HOME", "GIT_CONFIG_GLOBAL")

@pytest.fixture
def home(tmp_path, monkeypatch):
    """A fresh home for this test: HOME and USERPROFILE (Windows Python reads USERPROFILE)."""
    h = tmp_path / "home"
    h.mkdir()
    for k in LEAKS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    # Windows tools keep config in APPDATA/LOCALAPPDATA (gh, npm, pip, Go's os.UserConfigDir): inside the temp home.
    # Keep a build cache outside on purpose if needed (e.g. GOCACHE set explicitly), never by inheriting these.
    monkeypatch.setenv("APPDATA", str(h / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(h / "AppData" / "Local"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "test@example.invalid")
    return h
```

For a child process, build its env from this one scrubbed env (a copy of `os.environ` minus `LEAKS`, plus the above), never from the raw `os.environ`; when a path matters, assert where the program actually wrote. New repos: `git init -b main` (the default branch name varies).

## Subprocesses

```python
log = tmp_path / "out.log"
with open(log, "wb") as out:      # a file, not a pipe: on Windows a pipe keeps timeout= waiting for grandchildren
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", script, "--flag"], env=env, cwd=tmp_path,
                       stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, timeout=60)
text = log.read_text(encoding="utf-8")   # strict: a wrong encoding fails here instead of hiding
assert r.returncode == 0, text
```

- Argument lists, never `shell=True`. Explicit encoding: Windows defaults to the ANSI code page.
- `-I` (isolated) ignores every `PYTHON*` variable, `PYTHONUTF8` included: pass `-X utf8` with it.
- `capture_output=True` is fine for a child that starts no children of its own (a Python script that does not shell out).
- `taskkill /T` does not reach MSYS grandchildren: make fakes exit on their own, and a leaked child also keeps the temp dir locked.
- POSIX: to kill a whole tree, start it in its own session (`start_new_session=True`) and `os.killpg(p.pid, signal.SIGKILL)` on timeout, then `p.wait()`.

## Platform shell (generic helper)

```python
import filecmp, os, shutil, sys, pytest

WINDOWS = os.name == "nt"

def posix_sh():
    """Command that runs a #!/bin/sh script the way production does. Native Windows: Git's usr/bin/bash.exe
    --posix (same binary as sh.exe, cheaper to start), only if byte-identical; otherwise and elsewhere: sh."""
    found = shutil.which("sh")
    if not WINDOWS or not found:
        return ["sh"]
    d = os.path.dirname(os.path.abspath(found))
    usr_bin = d if os.path.basename(os.path.dirname(d)).lower() == "usr" else os.path.join(os.path.dirname(d), "usr", "bin")
    bash, sh = os.path.join(usr_bin, "bash.exe"), os.path.join(usr_bin, "sh.exe")
    try:
        return [bash, "--posix"] if filecmp.cmp(bash, sh, shallow=False) else ["sh"]
    except OSError:
        return ["sh"]

SH = posix_sh()          # subprocess.run([*SH, script, ...]); fakes get "#!/usr/bin/bash --posix" when len(SH) > 1
posix_only = lambda why: pytest.mark.skipif(WINDOWS, reason=f"POSIX only: {why}")
```

## In-process calls

- Call `main(argv)` in-process and keep one subprocess test for the real entry point.
- Values computed at import (`HOME = os.path.expanduser("~")`, env reads) are frozen before the fixture runs: `monkeypatch.setattr(mod, "HOME", str(home))`, or make the code read them late.
- `pytest.raises(SystemExit)` around `main()`; `monkeypatch.chdir`, never `os.chdir`; `monkeypatch.setattr(sys, "argv", [...])`; `capsys` for output.
- unittest: `mock.patch.dict(os.environ, {...})`, `contextlib.redirect_stdout`, `self.addCleanup`.

## Parallel and time limits

- **pytest-xdist**: two runs, `pytest -n N --dist worksteal -m "not serial"` then `pytest -n 0 -m serial`; choose N from measurements on each platform (on Windows shell-heavy suites gain little past ~4). `@pytest.mark.xdist_group("name")` only takes effect with `--dist loadgroup` (not with `worksteal`).
- **pytest-timeout**: `timeout = 300` in config, `@pytest.mark.timeout(n)` on known long tests. On Windows only the `thread` method exists: it ends the whole worker (without xdist, the whole run) and skips teardown. Keep `timeout=` on every subprocess anyway.
- `faulthandler_timeout = 300` (ini option) dumps the stack of a hung test.
- Full run with a short screen: `pytest -q -rfE --durations=30 > "$TMP/tests.log" 2>&1; tail -n 40 "$TMP/tests.log"`.

## unittest without pytest

Same rules: `setUp` makes the temp dir and `addCleanup` removes it (after the test's children are reaped; a failure to remove is reported, not ignored); markers as class/method attributes read by the repo's runner; `self.skipTest("why")`/`unittest.skipUnless(cond, "why")` for platform skips; `self.subTest` for variants of one scenario; `python -m unittest --durations=30` (3.12+).

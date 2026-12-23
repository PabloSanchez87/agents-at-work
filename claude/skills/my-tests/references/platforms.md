# Platform matrix

The repo's README says which platforms it supports. For each one the change can affect, check these traps; a test that cannot apply on a platform is skipped there with the reason.

## Native Windows

| Trap | What tests do |
|---|---|
| Launchers are PowerShell/`.cmd`; POSIX scripts run under Git Bash/MSYS; Windows Python/Node. | Test the launcher once at the boundary; the logic in-process. |
| **Process creation is expensive**, MSYS emulates `fork()` (measured example in SKILL.md). | Few processes per test, fakes that do not fork. |
| **Which shell**: `#!/bin/sh` scripts run under Git's `usr\bin\sh.exe` (bash in POSIX mode). `usr\bin\bash.exe` is the same binary and, on the measured machine, much cheaper to start (probably antivirus by path: check, do not assume). `Git\bin\bash.exe` is a launcher (a second process); `C:\Windows\System32\bash.exe` is WSL. | Use the production launcher. The `bash.exe --posix` speed-up is optional and guarded (optimising.md, fix 1): find it next to the `sh` on PATH, never `which bash`. |
| Paths come as `C:\x`, `C:/x`, `/c/x` and `/tmp/…` depending on who prints them. | `normcase` fixes case and separators only; MSYS forms need a helper (a regex, or `cygpath -m` once). Never assert a raw path string. In a fake `sh` script write `C:/x`, not `C:\x`. |
| CRLF from git and editors. | Open with `newline=""` or normalise before comparing; write scripts for `sh` with `\n`. |
| Encodings: the console uses the OEM code page (IBM437/850), pipes and files the ANSI one (cp1252), not UTF-8. | Explicit `encoding="utf-8"` on every read, write and subprocess, decoded strictly (no `errors="replace"`, which hides the bug). `PYTHONUTF8=1` only reaches children started without `-I`/`-E`; with `-I` pass `-X utf8`. To test the production encoding, run the real launcher and assert its bytes. |
| Open files cannot be deleted; git objects are read-only. | `tempfile.TemporaryDirectory()` (clears read-only bits) or an `onexc` handler that chmods. Close handles and reap owned children first; retry a sharing violation with a short deadline; if it still fails, fail and report the path (a leaked process): never `ignore_errors`. |
| `timeout=` with captured pipes waits for every descendant; `taskkill /T` does not reach MSYS grandchildren. | Output of commands that start children goes to files in the temp dir; fakes exit on their own. |
| Python reads `USERPROFILE`, not `HOME`; `gh`, npm, pip, Go keep config in `APPDATA`/`LOCALAPPDATA`. | Set HOME and USERPROFILE; point `APPDATA`/`LOCALAPPDATA` into the temp home when a tool under test uses them (not build caches). |
| Case-insensitive file system. | Never two names that differ only in case. |
| `os.symlink` needs Developer Mode or admin. | Skip with the reason when it fails, or use a junction for folders. |
| `python3` can be the Microsoft Store stub; a script is not an executable (WinError 193). | `sys.executable`; pass scripts to their interpreter. |
| Defender scans every file and process; a Dev Drive scans asynchronously but `%TEMP%` is usually on C:. | Measure before blaming it; exclusions are the user's/IT's call. |

## WSL

| Trap | What tests do |
|---|---|
| Linux semantics, but `/mnt/c` is slow (9P) and case-insensitive. | Temp dirs and fixtures on the Linux file system (`/tmp`), never `/mnt/c`. |
| Windows interop adds Windows folders to PATH: extensionless shims (`npm`, `code`, `docker`) can stand in for a missing Linux tool. | Build the child PATH explicitly, or check `shutil.which` does not return a path under `/mnt/`. |
| The Windows side (`%USERPROFILE%`, Windows app folders) is reachable. | Ordinary tests never touch it. An interop test (WSL path translation, calling `powershell.exe`) is explicitly marked and uses a private Windows temp dir as its home, never the real profile; skipped without interop. |

## Linux

| Trap | What tests do |
|---|---|
| `sh` is often dash: no bashisms, `echo` interprets `\n`. | Run `sh` scripts with `sh`, not bash, so bashisms fail here. |
| CI runs in containers, often as root, with no git identity or network. | Identity in the test env; permission-denied tests skip as root (`os.geteuid() == 0`) with the reason. |

## macOS

| Trap | What tests do |
|---|---|
| BSD tools (`sed -i ''`, `date`, `stat`); `timeout`, `realpath` and old `readlink -f` missing without coreutils; `/bin/bash` is 3.2 (no `mapfile`, no `${x,,}`). | POSIX options only, or Python for the logic. |
| Case-insensitive file system by default. | Never two names that differ only in case. |
| `/tmp` → `/private/tmp`, `$TMPDIR` under `/var/folders` → `/private/var`; Unix socket paths max 104 bytes. | Compare `os.path.realpath`; short socket paths (`tempfile.mkdtemp(dir="/tmp")`). |

## What the PR says

One line per platform: ran (command, result, time), not affected (why), or not reachable (who or which CI job covers it).

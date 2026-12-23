"""Isolating the user's home folder in tests, on Linux and on native Windows.

On native Windows Python's os.path.expanduser("~") reads USERPROFILE, not HOME: a test that only sets
HOME would let a Python script under test read and write the real ~/.config/my-herdr, ~/.cache/my-herdr,
Claude profiles or grant state. Every test that points the home folder somewhere uses home_env();
tests/test_home_isolation.py fails if a test file sets HOME by hand.
"""
import os, sys

# Native Windows: variables a child needs that a test's minimal base env often lacks. Without SystemDrive some
# Windows code expands "%SystemDrive%" to a literal folder in the current directory.
WINDOWS_KEEP = ("SystemDrive", "SystemRoot", "WINDIR")

# Hooks run by tests never write the user's decision log: its own tests remove this and point
# MY_HERDR_DECISION_LOG_CSV at a temp file. Set at import, so a hook run with env=None inherits it too.
os.environ["MY_HERDR_NO_DECISION_LOG"] = "1"

# Variables that would send a script outside the temporary home folder even with HOME set.
LEAKS = ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "CLAUDE_CONFIG_DIR",
         "CODEX_HOME")


def home_env(home, base=None):
    """A copy of base with HOME and USERPROFILE set to home. Without base, a copy of os.environ without
    LEAKS (a test that wants one of them sets it on the result)."""
    env = {k: v for k, v in os.environ.items() if k not in LEAKS} if base is None else dict(base)
    env["HOME"] = env["USERPROFILE"] = home
    # herdr-window adds Windows' System32 to its PATH when powershell.exe is missing in WSL: a missing
    # folder here, so a test with a minimal PATH never reaches the real Windows window that way.
    env["MY_HERDR_WINDOWS_SYSTEM32"] = os.path.join(home, "no-windows-system32")
    # Python scripts under test print UTF-8 to pipes, as on Linux (on Windows the default is the ANSI code page).
    env.setdefault("PYTHONUTF8", "1")
    if os.name == "nt":
        for k in WINDOWS_KEEP:
            if k not in env and k in os.environ:
                env[k] = os.environ[k]
        # The scripts run ${MY_HERDR_PYTHON:-python3}; on Windows python3 is the Microsoft Store alias, and
        # production always has MY_HERDR_PYTHON from link.ps1's launchers.
        env.setdefault("MY_HERDR_PYTHON", sys.executable.replace(os.sep, "/"))
    return env

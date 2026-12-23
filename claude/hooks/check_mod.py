#!/usr/bin/env python3
"""PostToolUse hook (my-herdr): after editing a file of a herdr mod linked in the app folder, runs
`herdr-app check` on that mod (under 1 s) and, ONLY if it fails, tells the agent with the error.
That way nobody takes a mod as good without checking it. Silent if it passes or if the file is not
part of a mod."""
import json, os, subprocess, sys

WINDOW = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "scripts", "herdr-window")
if os.name == "nt":  # native Windows: herdr-window is an sh script; talk to the app directly
    import shutil
    WINDOW = shutil.which("herdr-app") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "herdr-app", "herdr-app.exe")

APP = os.environ.get("HERDR_APP_HOME") or os.path.expanduser("~/.config/herdr-app")

def mod_of(path):
    real = os.path.realpath(path)
    mods = os.path.join(APP, "mods")
    try:
        names = os.listdir(mods)
    except OSError:
        return None
    for n in names:
        root = os.path.realpath(os.path.join(mods, n))
        if os.path.isdir(root) and real.startswith(root + os.sep):
            return n
    return None

def main():
    try:
        ev = json.load(sys.stdin)
    except ValueError:
        return 0
    ti = ev.get("tool_input") or {}
    path = ti.get("file_path") or ti.get("notebook_path")
    if not path or not path.endswith((".js", ".json", ".svg")):
        return 0
    m = mod_of(path)
    if not m:
        return 0
    try:
        r = subprocess.run([WINDOW, "check", os.path.join(APP, "mods", m)], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return 0   # no herdr-app (e.g. a server without the app): not checked
    output = (r.stdout + r.stderr).strip()
    if r.returncode == 0 and "check passed" in output:
        return 0
    lines = [l for l in output.splitlines() if "stranded" not in l and "runs for real" not in l][-12:]
    print(json.dumps({"decision": "block", "reason":
        f"my-herdr: `herdr-app check` of the mod '{m}' FAILS after this edit. Fix it before going on:\n" + "\n".join(lines)}))
    return 0

if __name__ == "__main__":
    sys.exit(main())

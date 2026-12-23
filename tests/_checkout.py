"""A small checkout of my-herdr in a temporary folder, for the tests of the installers: the real scripts and the real
manifest (scripts/modules.tsv); what the manifest lists is empty files, but the guards, which deny everything."""
import contextlib, importlib.util, os, shutil, sys
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(REPO, "scripts")
NAMES = ("link.sh", "unlink.sh", "link-windows-from-wsl.sh", "claude_memory.py", "claude_account.py", "preferences.py",
         "node_path.sh",    # link.sh sources it for ~/.nvm/current
         "modules.py", "modules.tsv", "installed.py", "install.py", "claude-settings.py", "update.py")
# Denies every call, as a guard that works does with the made-up one of the settings program.
GUARD = """print('{"hookSpecificOutput": {"permissionDecision": "deny"}}')\n"""


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def make(path):
    """The checkout, in that folder. Not a git one."""
    for name in (*(os.path.join("scripts", n) for n in NAMES), "claude/settings.my-herdr.json", "herdr/mods/my-commands/commands.json"):
        os.makedirs(os.path.dirname(os.path.join(path, name)), exist_ok=True)
        shutil.copyfile(os.path.join(REPO, name), os.path.join(path, name))
    with open(os.path.join(SCRIPTS, "modules.tsv"), encoding="utf-8") as f:
        rows = [x.split("\t") for x in f.read().splitlines() if x and not x.startswith("#")]
    for module, kind, name, source, _ in rows:
        file = os.path.join(path, source, *{"mod": ["mod.json"], "skill": ["SKILL.md"]}.get(kind, []))
        if not os.path.exists(file):
            write(file, name + "\n" if kind == "text" else GUARD if (module, kind) == ("guards", "hook") else "")
    write(os.path.join(path, "claude", "global", "10-core.md"), "new block\n")
    for piece in ("20-guards", "30-feedback", "40-tests", "50-core", "60-machines", "codex/20-machines"):
        write(os.path.join(path, "claude", "global", piece + ".md"))
    write(os.path.join(path, "claude", "global", "codex", "10-tests.md"), "codex rule\n")
    write(os.path.join(path, "herdr", "layouts", "my.json"), "{}")
    write(os.path.join(path, "herdr", "config", "keys.json"), "{}")


def load(path, env):
    """scripts/install.py of that checkout as a module, with its own copies of the ones it imports, as if in a process with
    this environment: some look at the home folder when they are imported."""
    names = [n[:-3] for n in NAMES if n.endswith(".py")]
    kept = {n: sys.modules.pop(n) for n in names if n in sys.modules}
    try:
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "path", list(sys.path)):
            spec = importlib.util.spec_from_file_location("install", os.path.join(path, "scripts", "install.py"))
            program = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(program)
        return program
    finally:
        for n in names:
            with contextlib.suppress(KeyError):
                del sys.modules[n]
        sys.modules.update(kept)

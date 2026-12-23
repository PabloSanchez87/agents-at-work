#!/usr/bin/env python3
"""What each module installs (scripts/modules.tsv), for the installers and the settings program.

  modules.py check                 every installed thing has exactly one line, and every source exists
  modules.py rows [<kind>]         kind, name, source and on|off|- of what this platform can install, tab-separated:
                                   off = the person turned it off, remove it; - = never chosen, leave it as it is
  modules.py help                  a command's help (stdin) without what it says of modules not installed (help_text)

Which modules are wanted: scripts/preferences.py. What is installed: ~/.config/my-herdr/modules, one <module>=on|off
line each, written by scripts/claude-settings.py, which runs before rows. A module that is off is not installed; its
files stay in the checkout. Exit: 0 ok, 1 problem, 2 usage."""
import contextlib, json, os, re, secrets, shutil, stat, sys, tempfile, time
from collections import Counter, namedtuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import preferences  # noqa: E402

REPO = os.path.dirname(HERE)
KINDS = ("command", "mod", "hook", "deny", "skill", "text")
NAMES = (*preferences.MODULES, "feedback")
Row = namedtuple("Row", "modules kind name source platform")   # modules: a tuple; platform: "" or "posix"
# Hook scripts renamed by the English migration (old name → new name). A hook that calls an old name, from any
# checkout (also the old ~/mi-herdr, which still exists), is the same hook and is replaced by the new one.
HOOK_RENAMES = {
    "guardian_secretos.py": "secrets_guard.py",
    "permiso_publicar.py": "publish_gate.py",
    "contexto_herdr.py": "herdr_context.py",
    "zsh_palabras.py": "zsh_words.py",
}


def load(repo=REPO):
    """The rows, in file order. ValueError with every malformed line: a row that cannot be read is never skipped."""
    rows, bad = [], []
    with open(os.path.join(repo, "scripts", "modules.tsv"), encoding="utf-8") as f:
        for n, line in enumerate(f.read().split("\n"), 1):
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.rstrip("\r").split("\t")
            if len(fields) != 5 or not all(x and x == x.strip() for x in fields):
                bad.append(f"line {n}: not five fields separated by one tab")
                continue
            owners, kind, name, source, platform = fields
            owners = tuple(owners.split("+"))
            unknown = [m for m in owners if m not in NAMES]
            if unknown:
                bad.append(f"line {n}: unknown module {', '.join(unknown)}")
            if kind not in KINDS:
                bad.append(f"line {n}: unknown kind {kind}")
            if platform not in ("-", "posix"):
                bad.append(f"line {n}: unknown platform {platform}")
            rows.append(Row(owners, kind, name, source, "" if platform == "-" else platform))
    if bad:
        raise ValueError("scripts/modules.tsv: " + "; ".join(bad))
    return rows


def chosen(prefs, before=None):
    """{module: "on", "off" or "-"}. Only "off", written by the person, removes what is installed; "-" is a module
    that is off because nobody chose it."""
    def literal(m):
        return prefs.get("feedback.mode" if m == "feedback" else "module." + m)
    return {m: "on" if on else "off" if literal(m) == "off" else "-"
            for m, on in preferences.modules(prefs, before).items()}


def state(row, states):
    """on, off or - of a row, from {module: on|off|-}."""
    got = [states[m] for m in row.modules]
    return "off" if "off" in got else "-" if "-" in got else "on"


def installed_path():
    return os.path.join(preferences.config_dir(), "modules")


def read_only(path):
    """Whether its owner took the write permission away; on Windows, the read-only mark. No file: False."""
    try:
        return not os.stat(path).st_mode & stat.S_IWUSR
    except OSError:
        return False


def make_writable(path):
    """For a copy or a temporary file of ours: Windows neither replaces nor deletes one marked read-only."""
    if read_only(path):
        os.chmod(path, stat.S_IMODE(os.stat(path).st_mode) | stat.S_IWUSR)


def remove_leftover(tmp):
    """Takes away what a run that was cut short left with the name of our temporary file. It may be another name of the
    checkout's own file (installed.hard_link) or a link: nothing is written through it, nor its permissions changed. A folder
    is an error."""
    with contextlib.suppress(FileNotFoundError):
        there = os.lstat(tmp)
        if stat.S_ISREG(there.st_mode) and there.st_nlink == 1:
            make_writable(tmp)
        os.unlink(tmp)


def replace(path, data, like=None, mode=None, mtime=None, look=None):
    """data in path in one step, through a link if it is one; None: the file goes. It keeps its permissions, or takes the
    ones of the file `like`, or `mode`; mtime: its date, in nanoseconds. On Windows another program may hold the
    file for a moment: a few short tries, and then the error. look: called before each try, as who has the file open may be
    saving it; it raises if the file is not to be changed any more. Between its look and the change there is still an
    instant, as short as it can be."""
    target = os.path.realpath(path)
    tmp, made = target + ".my-herdr-tmp", False
    try:
        if data is not None:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            remove_leftover(tmp)
            with open(tmp, "xb") as f:      # never one that is there
                made = True
                if os.path.exists(like or target):      # before the data: a file only its owner reads stays that way
                    shutil.copymode(like or target, tmp)
                    make_writable(tmp)
                elif mode is not None:
                    os.chmod(tmp, mode | stat.S_IWUSR)
                f.write(data)
            if mtime is not None:
                os.utime(tmp, ns=(mtime, mtime))
        for wait in (0.05, 0.1, 0.2, 0.4, None):
            try:
                if look:
                    look()
                if data is not None:
                    os.replace(tmp, target)
                elif os.path.exists(target):
                    os.unlink(target)
                return
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    except BaseException:
        if made:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        raise


def installed_text(states):
    return "".join(f"{m}={'on' if states[m] == 'on' else 'off'}\n" for m in NAMES)


def write_installed(states):
    """What is installed, for the mods and for rows. It says what the record says (scripts/installed.py)."""
    replace(installed_path(), installed_text(states).encode())


def installed():
    """{module: on?}, as the settings program left it."""
    try:
        got = preferences.load(installed_path())
        return {m: {"on": True, "off": False}[got[m]] for m in NAMES}
    except KeyError as e:
        raise ValueError(f"{installed_path()} does not say what is installed ({e}): run scripts/claude-settings.py first")


def help_text(text, on=None):
    """A command's help without its parts about a module that is not installed: [[module]]…[[/]], also over several lines.
    on: {module: on?}, by default what is installed; what cannot be read is shown. The sh commands use `modules.py help`."""
    if on is None:
        try:
            on = installed()
        except (OSError, ValueError):
            on = {}
    return re.sub(r"\[\[([a-z]+)\]\](.*?)\[\[/\]\]", lambda m: m[2] if on.get(m[1], True) else "", text, flags=re.S)


def here(rows, windows=os.name == "nt"):
    """The rows this platform can install."""
    return [r for r in rows if not (windows and r.platform == "posix")]


def _folders(path, marker):
    try:
        return {n for n in os.listdir(path) if os.path.isfile(os.path.join(path, n, marker))}
    except FileNotFoundError:
        return set()


def installed_things(repo=REPO):
    """{(kind, name)}: what the repo has to install, from the files themselves and not from the manifest."""
    with open(os.path.join(repo, "claude", "settings.my-herdr.json"), encoding="utf-8") as f:
        settings = json.load(f)
    with open(os.path.join(repo, "herdr", "mods", "my-commands", "commands.json"), encoding="utf-8") as f:
        commands = json.load(f)["commands"]
    things = {("command", c["name"]) for c in commands}
    things |= {("mod", n) for n in _folders(os.path.join(repo, "herdr", "mods"), "mod.json")}
    things |= {("skill", n) for n in _folders(os.path.join(repo, "claude", "skills"), "SKILL.md")}
    for groups in settings.get("hooks", {}).values():
        for h in (h for g in groups for h in g["hooks"]):
            m = re.search(r"([\w.-]+\.py)\"", h.get("command", ""))
            things.add(("hook", m.group(1) if m else h.get("command", "")))
    if settings.get("permissions", {}).get("deny"):
        things.add(("deny", "*"))
    top = os.path.join(repo, "claude", "global")
    for folder, prefix in ((top, ""), (os.path.join(top, "codex"), "codex:")):
        if os.path.isdir(folder):
            things |= {("text", prefix + n) for n in os.listdir(folder) if n.endswith(".md")}
    return things


def problems(repo=REPO):
    """What makes the manifest and the files disagree. Not empty: nothing may be installed (a guard nobody listed
    would silently stay out)."""
    try:
        rows = load(repo)
    except (OSError, ValueError) as e:
        return [str(e)]
    count = Counter((r.kind, r.name) for r in rows)
    out = [f"{kind} {name}: {n} lines" for (kind, name), n in sorted(count.items()) if n > 1]
    things = installed_things(repo)
    out += [f"{kind} {name}: no line in scripts/modules.tsv" for kind, name in sorted(things - set(count))]
    # A skill for Codex too is the same folder under another name.
    known = things | {("skill", "codex:" + name) for kind, name in things if kind == "skill"}
    out += [f"{kind} {name}: listed, but the repo does not have it" for kind, name in sorted(set(count) - known)]
    out += [f"{r.kind} {r.name}: {r.source} does not exist" for r in rows
            if not os.path.exists(os.path.join(repo, *r.source.split("/")))]
    return out


def script_of(cmd):
    """(name, path) of the claude/hooks/ script (or claude/statusline.py, the SessionEnd hook) a command points
    to, or None if it points to none. statusline.py counts as ours only with our SessionEnd argument (`end`, or
    the old `fin`): a status line script of the user's own with the same file name is not ours."""
    cmd = str(cmd or "").replace("\\", "/")
    script = r"/claude/(?:hooks/([\w.-]+\.py)|(statusline\.py))"
    m = re.search(rf'"([^"]*{script})"', cmd) or re.search(rf"(\S*{script})", cmd)
    if not m or (m.group(3) and not re.search(r"\s(?:end|fin)\s*$", cmd)):
        return None
    return (m.group(2) or m.group(3), m.group(1))


def script_path(s):
    """The path of what script_of() gives, to show it. None if it is not a plain path: with a blank or an "=" it may be
    a command with a value of the person's in it."""
    return s[1] if re.fullmatch(r"(?:[A-Za-z]:|~)?/[^\s=]*", s[1]) else None


def script_name(name):
    """The current name of a hook script (old pre-migration names map to the new ones)."""
    return HOOK_RENAMES.get(name, name)


def command_script(h):
    """The current name of the my-herdr script a hook calls, or None."""
    s = script_of(h.get("command"))
    return script_name(s[0]) if s else None


def hooks_of(settings):
    """[(event, matcher, hook)]."""
    return [(event, g.get("matcher"), h) for event, groups in settings.get("hooks", {}).items()
            for g in groups for h in g.get("hooks", [])]


def hook_names(rows, module=None):
    return {r.name for r in rows if r.kind == "hook" and (module is None or module in r.modules)}


def scripts_in(settings):
    """The hook scripts of any my-herdr checkout a settings.json calls, in any event, by their current name."""
    found = set()
    hooks = settings.get("hooks")
    for groups in hooks.values() if isinstance(hooks, dict) else []:
        for g in groups if isinstance(groups, list) else []:
            for h in (g.get("hooks") or []) if isinstance(g, dict) else []:
                s = script_of(h.get("command")) if isinstance(h, dict) else None
                if s:
                    found.add(script_name(s[0]))
    return found


def read_settings(folder):
    """A profile's settings.json; {} if it has none. ValueError if it cannot be read as one."""
    return read_settings_file(os.path.join(folder, "settings.json"))


def read_settings_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            settings = json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError:
        raise ValueError(f"{path} is not valid JSON; leaving it alone")
    if not isinstance(settings, dict):
        raise ValueError(f"{path} is not a JSON object; leaving it alone")
    return settings


def guards_off(folders, rows=None):
    """Whether these profiles have our hooks and none of them is a guard: how a computer is after a person turned the
    guards off. There is no mark that says so (an agent could write it). What cannot be read is never off."""
    try:
        rows = load() if rows is None else rows
        found = set().union(*(scripts_in(read_settings(f)) for f in folders))
    except (OSError, ValueError):
        return False
    return bool(found & hook_names(rows)) and not found & hook_names(rows, "guards")


def worktree_refusal(targets, repo=REPO):
    """Why this checkout may not install into these folders, or "". A linked git worktree goes away, and the hooks and
    links it left in a home would break with it (a test did it once). Only a test's temporary home may have them."""
    try:
        with open(os.path.join(repo, ".git"), encoding="utf-8") as f:
            git_dir = f.read().partition("gitdir:")[2].strip().replace("\\", "/")
    except OSError:     # a folder: a checkout of its own; missing: a downloaded copy
        return ""
    main, linked, _ = git_dir.rpartition("/.git/worktrees/")
    temporary = os.path.normcase(os.path.join(os.path.realpath(tempfile.gettempdir()), ""))
    real = [t for t in targets if not os.path.normcase(os.path.join(os.path.realpath(t), "")).startswith(temporary)]
    if not linked or not real:
        return ""
    return f"{repo} is a git worktree and may not install into {', '.join(real)}: run the installer from {os.path.normpath(main)}"


def version_managers(env, home):
    """For a program that runs with another home folder (env, home): a python3 that is a shim of a version manager finds its
    versions, and which one is chosen, in the person's own one."""
    real = os.path.expanduser("~")
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(real, ".local", "share")
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(real, ".config")
    for name, folder in (("PYENV_ROOT", os.path.join(real, ".pyenv")), ("ASDF_DATA_DIR", os.path.join(real, ".asdf")),
                         ("MISE_DATA_DIR", os.path.join(data, "mise")), ("MISE_CONFIG_DIR", os.path.join(config, "mise"))):
        if os.path.isdir(folder):
            env.setdefault(name, folder)
    if os.path.isfile(os.path.join(real, ".tool-versions")):
        shutil.copyfile(os.path.join(real, ".tool-versions"), os.path.join(home, ".tool-versions"))


def is_terminal(stream):
    """isatty(), which on Windows also says yes for NUL: there, a console is asked for its mode."""
    if not stream.isatty() or os.name != "nt":
        return stream.isatty()
    import ctypes, msvcrt
    try:
        handle = msvcrt.get_osfhandle(stream.fileno())
    except (OSError, ValueError):
        return False
    return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(handle), ctypes.byref(ctypes.c_ulong())))


def at_terminal():
    """A person can answer: a real terminal both ways, and not the session of an agent."""
    return "CLAUDECODE" not in os.environ and is_terminal(sys.stdin) and is_terminal(sys.stdout)


def new_code():
    return f"{secrets.randbelow(10000):04d}"


def confirm_guards_off(lost):
    """Asks the person before the guards go (lost: lines that say what goes and from where). True, False, or None if
    there is nobody to ask. A code seen on the screen, not a fixed yes: that could come from a pipe."""
    if not at_terminal():
        return None
    code = new_code()
    print("This turns the guards off:\n  " + "\n  ".join(lost) + "\n"
          "Without them nothing stops an agent that reads secret files with a command, pushes or merges to main, runs\n"
          "things on a linked machine or changes the branch another session works in.\n"
          "To put them back: scripts/preferences.py set module.guards on, and run the installer (scripts/link.sh, or\n"
          "scripts/link.ps1 on native Windows).")
    try:
        return input(f"Type {code} to turn them off (anything else stops here): ").strip() == code
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if argv == ["help"]:    # bytes: the same text on every platform
        sys.stdout.buffer.write(help_text(sys.stdin.buffer.read().decode("utf-8")).encode("utf-8"))
        return 0
    if argv != ["check"] and not (argv[:1] == ["rows"] and len(argv) <= 2 and set(argv[1:]) <= set(KINDS)):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    try:
        bad = problems()
        if bad:
            raise ValueError("\n  ".join(["the manifest and the repo disagree:", *bad]))
        if argv[0] == "rows":
            there, want = installed(), chosen(preferences.load())
            states = {m: "on" if there[m] else "-" if want[m] == "on" else want[m] for m in NAMES}
            for r in here(load()):
                if argv[1:] in ([], [r.kind]):
                    print("\t".join((r.kind, r.name, r.source, state(r, states))))
    except (ValueError, OSError) as e:
        print(f"modules: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

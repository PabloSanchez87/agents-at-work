#!/usr/bin/env python3
"""What scripts/link.sh and my-unlink do, as one list: it is worked out whole, shown, and that same list is done, all of it or
nothing. Not on the PATH.

  install.py [--add] [--prune] [--dry-run]     what is in scripts/modules.tsv, by module, into the Claude Code profiles, the
                                               herdr app folder, ~/.local/bin and Codex. --prune: only the old mi-herdr names
                                               go. Neither: both
  install.py --unlink [--force] [--dry-run]    takes out what this checkout put, and gives back what was there
  install.py --window <folder> [--unlink] <command...>
                                               from scripts/link-windows-from-wsl.sh: runs the command that changes the Windows
                                               app's folder, and writes down what cannot be recognised there later
  install.py --make-way <commit>               a step of my-update: takes out what the version at that commit does not have

--dry-run writes nothing. "Go on?" is asked only at a terminal, the first time or if something of the person's is replaced;
without a terminal that is left alone, but for a block of ours that they wrote in, which is replaced and stays in its .bak.
Codex, the shared Claude memory and git's configuration are apart: a failure there warns, only that is undone, and the record
does not name it.
Exit: 0 ok, 1 nothing was changed, or it says what to put back by hand, 2 usage."""
import codecs, contextlib, glob, importlib.util, json, os, re, shlex, shutil, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I does not add it
import claude_account  # noqa: E402
import claude_memory  # noqa: E402
import installed  # noqa: E402
import modules  # noqa: E402
import preferences  # noqa: E402
import update  # noqa: E402

_spec = importlib.util.spec_from_file_location("claude_settings", os.path.join(modules.HERE, "claude-settings.py"))
settings = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(settings)

WINDOWS = os.name == "nt"
# The checkout as the person names it, maybe through a link; on native Windows its real path, as link.ps1 always took it.
TOP = os.path.dirname(os.path.dirname((os.path.realpath if WINDOWS else os.path.abspath)(__file__)))
REPO = settings.REPO
ENVIRONMENT = os.path.join("environment.d", "10-my-herdr-path.conf")    # written by link.sh, only where systemd needs it


def warn(text):
    print(f"WARNING: {text}", file=sys.stderr)


# ---------- What differs by platform ----------
# On native Windows (scripts/link.ps1) a folder is a junction; a layout and keys.json, a hard link, or a copy from another drive; a
# theme, a copy; and a command, two launchers.


places = claude_account.places


def names_in(folder):
    return [os.path.basename(f) for f in glob.glob(os.path.join(glob.escape(TOP), "herdr", folder, "*.json"))]


def app_links(app):
    """The layouts and keys.json: hard links on native Windows, links elsewhere."""
    return [*(os.path.join(app, "layouts", name) for name in names_in("layouts")),
            *(os.path.join(app, name) for name in names_in("config") if name != "settings.json")]


def hard_links(app):
    """The same, of the hard links: only native Windows has them (put)."""
    return app_links(app) if WINDOWS else []


def whole_files(app, commands=None):
    """The files that this installer writes whole, by name, as the checkout has them: with hard_links(), the only ones that
    my-unlink takes out by their digest, whatever the record says (installed.fate, exact). commands: None for the Windows app's
    folder, from WSL."""
    out = [os.path.join(app, "settings.json")]
    if WINDOWS or commands is None:     # the themes are copies there
        out += [os.path.join(app, "themes", name) for name in names_in("themes")]
    if WINDOWS:         # the launchers, and the lists of what an older link.ps1 put
        out += [os.path.join(commands, r.name + end) for r in modules.here(modules.load(), WINDOWS) if r.kind == "command" for end in ("", ".cmd")]
        out += lists_of(app)
    return out


def put(todo, kind, path, source, module="core"):
    """One thing of the checkout in its place. kind: command, mod, skill, layout, theme or config. All are links, but on native
    Windows; there a keys.json of the person's is always kept beside ours."""
    if WINDOWS and kind == "command":
        if launcher(todo, path, sh_launcher(source), module) and os.environ.get("CLAUDE_CODE_GIT_BASH_PATH"):
            launcher(todo, path + ".cmd", cmd_launcher(os.path.basename(path)), module)
        return
    if WINDOWS and kind in ("layout", "theme", "config"):
        data = installed.read(os.path.join(TOP, source))
        unit, ops = add_theme(todo, path, data, module) if kind == "theme" else \
            installed.add_hardlink(todo.had, path, TOP, source, replace=kind == "config", listed=todo.listed, module=module)
        if ops or os.path.isfile(path) and installed.read(path) == data:
            todo.add([unit] * bool(unit), ops, path)        # none: a link of theirs, to one with the same in it
            if ops and kind != "theme" and not same_drive(os.path.dirname(path)):
                warn(f"{path} is a copy, for this checkout is on another drive: a change in it reaches herdr only when this script "
                     "runs again")
        else:       # of the person's, or ours and they edited it
            warn(f"{path} is not as my-herdr has it; leaving it alone")
        return
    unit, ops = installed.add_link(todo.had, path, TOP, source, module=module)
    if unit is None:
        warn(f"{path} {'links somewhere else' if installed.link_at(path) else 'exists and is not a link'}; leaving it alone")
    elif any(op.theirs for op in ops) and not todo.replace:
        warn(f"{path} links somewhere else; leaving it alone")
    else:
        todo.add([unit], ops, path)


def take(todo, kind, path, source):
    """The same, out, because its module is off: only a link to this checkout's; the same name from another one, or
    a file of the person's, stays."""
    now, target = installed.link_at(path), os.path.join(TOP, source)
    if WINDOWS and kind == "command" and not now:
        return take_launchers(todo, path, source)
    if now and (now == target or os.path.realpath(path) == os.path.realpath(target)):
        unit = installed._unit("link", path=installed.spot(path))
        todo.add([], installed.taking_out(todo.had.get(installed.identity(unit), unit)), path)
    elif now is None:
        todo.places.append(installed.spot(path))


MARKS = (b"my-herdr launcher", b"Lanzador de mi-herdr")


def sh_path(path):
    """C:\\x as Git Bash names it: /c/x."""
    return "/" + path[0].lower() + path[2:].replace("\\", "/")


def sh_launcher(source):
    """The command for Git Bash. It has the Python that link.ps1 found: python3 may be the Microsoft Store's, which is none."""
    # Git Bash gives a path with one of these to a program of Windows as it is, /c/...: there it goes as C:/...
    odd = source.endswith(".py") and re.search(r"[';\[]", REPO)
    folder = REPO.replace("\\", "/") if odd else sh_path(REPO)
    return sh_text(sh_path(os.environ.get("MY_HERDR_PYTHON") or sys.executable), f"{folder}/{source}")


def sh_text(python, script):
    # -X utf8: with -I the variables that say it do not count, and an emoji to a pipe would stop the script (cp1252).
    run = f'exec "{python}" -X utf8 -I "{script}" "$@"\n' if script.endswith(".py") else \
        f'MY_HERDR_PYTHON=${{MY_HERDR_PYTHON:-"{python}"}}; export MY_HERDR_PYTHON\nexec sh "{script}" "$@"\n'
    return f"#!/bin/sh\n# my-herdr launcher (scripts/link.ps1): do not edit.\n{run}".encode()


def cmd_launcher(name):
    """The one for PowerShell and cmd, beside it: runs it with Git's bash.exe. cmd reads it in the console's code page, so a user
    folder with an accent goes as a variable."""
    bash = os.environ["CLAUDE_CODE_GIT_BASH_PATH"]
    for var in ("ProgramFiles", "LOCALAPPDATA", "USERPROFILE"):
        folder = os.environ.get(var, "").rstrip("\\")
        if folder and bash.lower().startswith(folder.lower() + "\\"):
            bash = f"%{var}%{bash[len(folder):]}"
            break
    return cmd_text(name, bash)


LEAVE = "(goto) 2>nul & "


def cmd_text(name, bash):
    # my-unlink deletes its own .cmd, and my-update may write its own again. cmd reads the file line by line: with (goto) it does not
    # look for the next one.
    leave = LEAVE if name in ("my-unlink", "my-update") else ""
    return (f"@echo off\r\nrem my-herdr launcher (scripts/link.ps1): do not edit.\r\n{leave}\"{bash}\" \"%~dp0{name}\" %*\r\n"
            ).encode("ascii", "replace")


def marked(path):
    """What a launcher of ours has, of any checkout; None if there is none, or it is something else."""
    data = installed.read(path) if installed.link_at(path) is False and os.path.isfile(path) else None
    return data if data and any(mark in data for mark in MARKS) else None


def as_written(path, data):
    """Whether a launcher has the text that we write and no other, with any path of Python, of the checkout or of bash: if not, the
    person edited it, and it is not ours to take out."""
    text = data.decode("utf-8", "replace")
    if path.endswith(".cmd"):
        bash = re.search(r'"([^"\r\n]*)" "%~dp0', text)
        want = cmd_text(os.path.basename(path)[:-len(".cmd")], bash[1]) if bash else b""
        return bool(bash) and data in (want, want.replace(LEAVE.encode(), b""))        # the first my-update.cmd did not have it
    python, script = re.search(r'(?:^exec |:-)"([^"\n]*)"', text, re.M), re.search(r'"([^"\n]*)" "\$@"\n', text)
    return bool(python and script) and data == sh_text(python[1], script[1])


def runs_this(data, source=""):
    """Whether what a launcher has runs that script of this checkout, or any if none is said, by this name of its folder or another."""
    got = re.search(rb'"(?:/([a-z])|([A-Za-z]):)(/[^"]*)" "\$@"', data or b"")
    if not got:
        return False
    script, top = (
        os.path.normcase(os.path.realpath(p)) for p in (f"{(got[1] or got[2]).decode()}:{got[3].decode(errors='replace')}", os.path.join(TOP, source)))
    return script == top if source else installed.below(script, top)


def our_launchers(commands):
    """The launchers of this checkout that there are, by what is in them: {path: what it has}. A .cmd, by the one beside it. One
    that the person edited, with nothing: it is not as we left it."""
    out = {}
    for r in modules.load():
        path = installed.spot(os.path.join(commands, r.name))
        if r.kind == "command" and runs_this(marked(path), r.source):
            out.update({p: marked(p) if as_written(p, marked(p)) else b"" for p in (path, path + ".cmd") if marked(p) is not None})
    return out


def launcher(todo, path, data, module):
    """One launcher in its place; gives whether it is there. One with our mark is brought up to date: another Python, another
    checkout."""
    now = marked(path)
    if now is None:
        unit, ops = installed.add_file(todo.had, path, data, module=module)
        if not ops:
            warn(f"{path} exists and is not a my-herdr launcher; leaving it alone")
            return False
    else:
        path = installed.spot(path)
        unit, ops = installed._unit("file", file=path, digest=installed.digest(data), module=module), []
        unit.update(installed._kept(todo.had.get(installed.identity(unit)), "earlier"))      # or a second pass would write the record again
        if now != data:
            if as_written(path, now):       # one that the person edited is written over, and never taken for ours later
                unit["earlier"] = installed.digest(now)
            ops = [installed.Write(path, now, data, [f"~ {installed.shown(path)}"])]
    todo.add([unit], ops, path)
    return True


def take_launchers(todo, path, source):
    """The two of a command, out: only if the first one runs this checkout's script, or it is gone and we had put the other. One that
    the person edited stays."""
    data, cmd = marked(path), marked(path + ".cmd")
    gone = installed.link_at(path) is None
    ours = runs_this(data, source)
    if gone:
        todo.places.append(installed.spot(path))
        ours = installed.identity(installed._unit("file", file=installed.spot(path + ".cmd"))) in todo.had
    for file, has in ((path, data), (path + ".cmd", cmd)):
        if ours and has is not None and not as_written(file, has):
            warn(f"{file} is not as my-herdr left it; leaving it alone")
        elif ours and has is not None:
            unit = installed._unit("file", file=installed.spot(file), digest=installed.digest(has))
            todo.add([], installed.taking_out(unit), file)
        elif ours and installed.link_at(file) is None:
            todo.places.append(installed.spot(file))


def add_theme(todo, path, data, module):
    """A theme, which herdr only reads: a copy. Where a link.ps1 from before the record was, the ones with our names are ours; if
    one differs, an older one of ours and one that the person edited look the same, so it is kept beside."""
    path = installed.spot(path)
    unit, ops = installed.add_file(todo.had, path, data, module=module)
    if ops or not todo.listed or installed.link_at(path) is not False or not os.path.isfile(path):
        return unit, ops
    unit = installed._unit("file", file=path, digest=installed.digest(data), module=module)
    if installed.read(path) == data:
        return unit, []
    unit["copy"] = beside = installed.free(path + ".before-my-herdr")
    return unit, [installed.Move(path, beside, [f"~ {installed.shown(path)}: what it had is kept as {installed.shown(beside)}"]),
                  installed.Write(path, None, data, [f"+ {installed.shown(path)}"])]


def same_drive(folder):
    """Whether a file there, in a folder that may be missing yet, can be one with the checkout's."""
    while not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    return os.stat(folder).st_dev == os.stat(TOP).st_dev


def own_settings(todo, app):
    """A very old link.ps1 left herdr's settings.json as one file with the checkout's, and herdr writes in it: a file of its own."""
    path = installed.spot(os.path.join(app, "settings.json"))
    if not os.path.isfile(path) or not installed.one_file(path, os.path.join(TOP, "herdr", "config", "settings.json")):
        return
    data = herdr_settings()
    unit = installed._unit("file", file=path, digest=installed.digest(data))
    todo.units = [u for u in todo.units if installed.identity(u) != installed.identity(unit)]
    line = f"~ {installed.shown(path)}: a file of its own, not the checkout's"
    todo.add([unit], [installed.Write(path, installed.read(path), data, [line])], path)


def lists_of(app):
    """The list of its files that a link.ps1 from before the record left, and the one of an older mi-herdr."""
    return [installed.spot(os.path.join(app, "layouts", name)) for name in (".my-herdr-links", ".mi-herdr-links")]


def listed_for(had, app):
    """What that list has, if a link.ps1 from before this wrote it: the record does not name it. There may be one of the settings."""
    return () if installed.identity(installed._unit("file", file=lists_of(app)[0])) in had else installed.listed_before(app)


def list_for_before(todo, app):
    """The list of its files that a link.ps1 from before the record looks for (installed.listed_before): without it, running that
    one again would take ours for the person's, and herdr's settings.json for one to replace."""
    path = lists_of(app)[0]
    if installed.link_at(path) is False and not os.path.isfile(path):
        return
    names = [("" if os.path.basename(os.path.dirname(u["path"])) == "layouts" else "config/") + os.path.basename(u["path"])
             for u in todo.units if u["kind"] == "hardlink" and u["origin"] == "ours"] + ["config/settings.json"]
    names += [os.path.basename(u["path"]) for u in todo.had.values()        # one that the checkout does not have any more
              if u["kind"] == "hardlink" and u["origin"] == "ours" and os.path.dirname(u["path"]) == os.path.dirname(path)
              and os.path.basename(u["path"]) not in names and os.path.isfile(u["path"])]
    now = data = installed.read(path)
    ops = []
    if now is None or not {*names} <= {*map(str.strip, now.decode("utf-8-sig", "replace").splitlines())}:
        data = "".join(n + "\r\n" for n in names).encode()
        ops = [installed.Write(path, now, data, [f"{'+' if now is None else '~'} {installed.shown(path)}"])]
    unit = installed._unit("file", file=path, digest=installed.digest(data))
    earlier = {"earlier": installed.digest(now)} if ops and now else installed._kept(todo.had.get(installed.identity(unit)), "earlier")
    todo.add([{**unit, **earlier}], ops, path)


def herdr_settings():
    """What herdr's settings.json starts with: it is each computer's (zoom, sounds, the WSL distro). The distro is of a computer
    with WSL: not on native Windows."""
    data = installed.read(os.path.join(TOP, "herdr", "config", "settings.json"))
    if not WINDOWS:
        return data
    return (json.dumps({k: v for k, v in json.loads(data.decode("utf-8-sig")).items() if k != "wsl"}, indent=2, ensure_ascii=False) + "\n").encode()


# The names from before the English migration: {folder: {name: its source in a mi-herdr checkout}}.
# The mods are also in link-windows-from-wsl.sh; a test keeps them equal.
OLD_MODS = "archivos archivos-menu archivos-prompt editar visor mi-espacios mi-estado mi-fric mi-servicios mi-tabs mi-vigilar"
OLD_COMMANDS = {"herdr-ventana": "scripts/herdr-ventana", "mi-issue": "scripts/issue.sh", "lanzar-hijo": "scripts/lanzar-hijo.sh",
                "mi-retro": "scripts/retro.py", "mi-cola": "scripts/cola.py", "mi-env": "scripts/mi_env.py",
                "mi-permiso": "scripts/mi_permiso.py", "mi-version": "scripts/nueva-version.sh",
                "mi-herdr-render": "herdr/mods/visor/render.sh"}


def prune(app, commands):
    """[operation]: an old name goes only if it is a link into a mi-herdr checkout, not this one, or a launcher with its mark."""
    old = [(os.path.join(commands, name + end), source) for name, source in OLD_COMMANDS.items() for end in (("", ".cmd") if WINDOWS else ("",))]
    old += [(os.path.join(app, "layouts", "mi.json"), "herdr/layouts/mi.json")]
    old += [(os.path.join(app, "mods", name), "herdr/mods/" + name) for name in OLD_MODS.split()]
    ops, listed = [], installed.listed_before(app)
    for path, source in old:
        target = installed.link_at(path)
        if target:
            root = target[:-len(source) - 1] if target.replace(os.sep, "/").endswith("/" + source) else ""
            if root and os.path.normcase(root) != os.path.normcase(TOP) and (
                    os.path.basename(root) == "mi-herdr" or any(os.path.isfile(os.path.join(root, *x.split("/")))
                                         for x in ("claude/settings.mi-herdr.json", "herdr/layouts/mi.json"))):
                ops.append(installed.Link(path, target, None))
            else:
                warn(f"{path} points to {target}, not to a mi-herdr checkout; leaving it alone")
        elif target is False:
            data = installed.read(path) if os.path.isfile(path) else b""
            if b"Lanzador de mi-herdr" in data:
                ops.append(installed.Write(path, data, None, [f"- {path} (a launcher of the old mi-herdr)"]))
            elif os.path.normcase(installed.spot(path)) not in listed:      # its layout, a copy: my-unlink names it
                warn(f"{path} exists and is not ours; leaving it alone")
    return ops


# ---------- The list ----------

class Todo:
    """What is going to be done: the units there will be, the places decided about and the operations."""
    def __init__(self, had, replace, listed=(), fresh=False, seen=None):
        self.had, self.replace = had, replace       # replace: whether something of the person's may be (they are asked)
        self.listed = listed        # listed_for()
        self.fresh = fresh          # settings.told()
        self.seen = set() if seen is None else seen     # the places done: two profiles, or Codex, may share a folder through a link
        self.units, self.places, self.ops = [], [], []

    def add(self, units, ops, *paths):
        self.units += units
        self.ops += ops
        self.places += map(installed.spot, paths)

    def folder(self, path):
        self.add(*installed.add_folders(self.had, path))

    def block(self, path, text):
        """Our block in a CLAUDE.md or an AGENTS.md, through a link if it is one."""
        if (installed.read(path) or b"")[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):     # > in PowerShell 5.1
            name = "'" + path.replace("'", "''") + "'" if WINDOWS else shlex.quote(path)
            how = f"(Get-Content -Raw {name}) | Set-Content -Encoding UTF8 -NoNewline {name}" if WINDOWS else \
                f"iconv -f UTF-16 -t UTF-8 {name} > new.md, and put new.md in its place"
            raise ValueError(f"{path} is saved as UTF-16, and our block is UTF-8. Save it as UTF-8 ({how}) and run the installer again")
        try:
            unit, ops = installed.add_block(self.had, path, text)
        except ValueError as e:     # it names the file
            raise ValueError(f"{e}. Add it where the block ends and run the installer again")
        old = any(mark.encode() in (op.before or b"") for op in ops for mark in (installed.BEGIN, installed.OLD_BEGIN))
        copied, aside = installed.copy_of(self.had, path, ops[0] if ops else None, self.fresh and not old)
        self.add([unit, *[copied] * bool(copied)], aside + ops, unit["file"])


class Apart:
    """A part of the list whose failure only warns: it is undone alone, and the rest goes on."""
    theirs, adds = False, None

    def __init__(self, todo, failed):
        self.todo, self.text, self.path, self.done, self.failed, self.left = todo, failed, failed, False, False, ""

    def do(self):
        try:
            installed.run(self.todo.ops)
            self.done = True
        except (OSError, ValueError, installed.NotRestored) as e:
            self.failed = True
            warn(f"{self.text}: {e}")

    def undo(self):
        bad = []
        for op in reversed(self.todo.ops if self.done else []):
            try:
                op.undo()
            except OSError as e:
                bad.append(f"{op.path} ({e}): {op.by_hand()}")
        if bad:
            self.left = "; ".join(bad)
            raise OSError("could not be undone")

    def by_hand(self):
        return self.left


def flat(ops):
    """The operations one by one, with the ones of each part apart."""
    return [x for op in ops for x in (op.todo.ops if isinstance(op, Apart) else [op])]


def unblocked(parts):
    """The parts apart that can be done: one with a file or a folder that cannot be changed is left out, and it says so."""
    for part in parts:
        marked = {f"{why}: {installed.shown(p)}" for p, why in filter(None, map(installed.blocked, part.todo.ops))}
        if marked:
            warn(f"{part.text}: {', '.join(sorted(marked))}")
        elif part.todo.ops or part.todo.units or part.todo.places:
            yield part


def forget(failed, had):
    """The record says again, of the parts that failed, what it said before."""
    if not failed:
        return
    loaded = installed.load()
    places_ = {os.path.normcase(p) for part in failed for p in part.todo.places}
    names = {installed.identity(u) for part in failed for u in part.todo.units}
    before = [u for i, u in had.items() if i in names or os.path.normcase(installed.where(u)) in places_]
    names |= {installed.identity(u) for u in before}
    units = [u for u in loaded[1]["units"] if installed.identity(u) not in names] + before
    first, last = installed.save(loaded, {**loaded[1], "units": installed.ordered(units)})
    installed.run([*first, *last])


# ---------- Installing ----------

def profiles(current):
    """The Claude Code profiles: the current one and, with a second account, ~/.claude and the second one, if they
    exist; on native Windows the second one is made. Each folder once."""
    second, out = claude_account.second_profile(), {}
    for folder in [current, *([claude_account.WORK, second] if second else [])]:
        if folder == current or WINDOWS and folder == second or os.path.isdir(folder):
            out.setdefault(os.path.normcase(os.path.realpath(folder)), folder)
    return list(out.values())


def no_second():
    """Why what the person wrote in second-profile names no second profile; None if it does, or they wrote nothing."""
    file = claude_account.conf("second-profile")
    if claude_account.second_profile() or not os.path.isfile(file):
        return None
    try:
        line = (installed.read(file).decode("utf-8-sig").splitlines() or [""])[0].strip().strip('"').strip()
    except OSError as e:
        return f"{file} cannot be read ({e.strerror}): no second profile"
    except UnicodeDecodeError:
        return f"{file} is not UTF-8: no second profile. Write it again as UTF-8" + " (Set-Content -Encoding UTF8)" * WINDOWS
    if not line:
        return None
    if not os.path.isabs(os.path.expanduser(line)):
        return f"{file}: '{line}' is not a full path ({'C:' + chr(92) if WINDOWS else '/'}... or ~/...): no second profile"
    return f"{file}: the second profile is the default one ({claude_account.WORK}): ignoring it"


def unguarded(claude):
    """The profiles that have no guards, for an error that stopped the installer: on a new computer it does not install them
    first. Empty if the person turned them off."""
    try:
        folders = [] if modules.chosen(preferences.load())["guards"] == "off" else profiles(claude)
    except (OSError, ValueError):       # that is what the error is about
        return []

    def without(folder):
        try:
            return not os.path.isfile(settings.path_of(folder)) or not guards_for_bash(modules.read_settings(folder))
        except OSError:     # nobody knows
            return False
        except (ValueError, AttributeError, TypeError):     # a broken file: Claude Code reads no hook in it either
            return True
    return list(filter(without, folders))


def migrate(dry):
    """Once, on a computer that had a second account before it could be configured: ~/.claude-personal with the
    guards becomes the second profile, and its shared memory, a link already there, the choice of sharing it. Only while
    there is no record of an installation (it was looked for in that one) and second-profile does not exist: to empty it or to delete
    it is the person's choice. Not on native Windows, where link.ps1 never did it.
    Gives the files it wrote."""
    second, share = claude_account.conf("second-profile"), claude_account.conf("share-memory")
    old = os.path.join(claude_account.HOME, ".claude-personal")
    if WINDOWS or installed.load()[0] != "missing" or os.path.lexists(second) or not os.path.isdir(old) or not claude_account.guarded(old):
        return []
    if dry:
        print(f"first, {second} is written (second Claude profile ~/.claude-personal, found with its hooks); the list is without it")
        return []
    modules.replace(second, b"~/.claude-personal\n")
    print(f"wrote: {second} (second Claude profile ~/.claude-personal, found with its hooks)")
    f = claude_memory.folders(TOP)
    if f and claude_memory.points_to(f[1], f[0]) and not os.path.lexists(share):
        modules.replace(share, b"")
        print(f"wrote: {share} (its Claude memory was already shared)")
        return [second, share]
    return [second]


def text_of(rows, state, codex):
    """The text of the block: the pieces of claude/global that are on, in the order of the manifest."""
    return b"".join(installed.read(os.path.join(TOP, r.source)) for r in rows
                    if r.kind == "text" and state(r) == "on" and r.name.startswith("codex:") == codex)


def rows_of(todo, rows, state, kind, place):
    """Each row of a kind: in its place if its module is on, out if the person turned it off. Nobody chose it: as it is.
    place: name -> path, or None."""
    for r in rows:
        path = place(r.name) if r.kind == kind and state(r) in ("on", "off") else None
        if not path or installed.spot(path) in todo.seen:
            continue
        todo.seen.add(installed.spot(path))
        if state(r) == "on":
            put(todo, kind, path, r.source, "+".join(r.modules))
        else:
            take(todo, kind, path, r.source)


def main_part(todo, folders, rows, state, before_record, app, commands):
    for name in ("mods", "layouts", "themes"):
        todo.folder(os.path.join(app, name))
    rows_of(todo, rows, state, "mod", lambda name: os.path.join(app, "mods", name))
    for kind, folder in (("layout", "layouts"), ("theme", "themes"), ("config", "")):
        for f in sorted(glob.glob(os.path.join(glob.escape(TOP), "herdr", folder or "config", "*.json"))):
            path, name = os.path.join(app, folder, os.path.basename(f)), os.path.basename(f)
            if (kind, name) != ("config", "settings.json"):
                put(todo, kind, path, f"herdr/{folder or 'config'}/{name}")
                continue
            unit, ops = installed.add_file(todo.had, path, herdr_settings(), seed=True, before_record=before_record)
            if unit:
                todo.add([unit], ops, path)
    todo.folder(commands)
    rows_of(todo, rows, state, "command", lambda name: os.path.join(commands, name))
    text, done = text_of(rows, state, codex=False), set()
    for folder in folders:
        todo.folder(os.path.join(folder, "skills"))
        rows_of(todo, rows, state, "skill", lambda name: None if name.startswith("codex:") else os.path.join(folder, "skills", name))
        path = os.path.join(folder, "CLAUDE.md")
        if os.path.realpath(path) not in done:      # two profiles may share one through a link
            done.add(os.path.realpath(path))
            todo.block(path, text)
    return done


def codex_part(todo, rows, state, codex, done):
    """Only where Codex is installed: the skills that are not about Claude Code and the block of claude/global/codex."""
    todo.folder(os.path.join(codex, "skills"))
    rows_of(todo, rows, state, "skill", lambda name: os.path.join(codex, "skills", name[len("codex:"):]) if name.startswith("codex:") else None)
    path, text = os.path.join(codex, "AGENTS.md"), text_of(rows, state, codex=True)
    # With nothing for Codex, only a block that is already there is emptied, and only if the person turned it off.
    off = any(r.kind == "text" and r.name.startswith("codex:") and state(r) == "off" for r in rows)
    try:
        if text or off and installed.block_in(installed.read(path) or b"") is not None:
            if os.path.realpath(path) in done:
                warn(f"{path} is the same file as a CLAUDE.md: it has that block, and not Codex's own")
            else:
                todo.block(path, text)
    except ValueError as e:
        warn(f"{e}; leaving {path} alone")


def menu_part(todo, rows, state, app):
    """The second account in herdr's + menu, in the computer's own programs.json: with a second profile and my-claude on."""
    path, second = os.path.join(app, "programs.json"), claude_account.second_profile()
    row = next(r for r in rows if r.kind == "command" and r.name == "my-claude")
    if second and state(row) == "-":
        return
    add = bool(second) and state(row) == "on"
    if WINDOWS and add:     # without both launchers it would run nothing, or something of the person's
        ours = {u["file"] for u in todo.units if u["kind"] == "file"}
        name = os.path.join(places()[2], row.name)
        add = all(installed.spot(p) in ours or marked(p) is not None for p in (name, name + ".cmd"))
    got = claude_account.menu_change(path, add)
    if not got:
        return
    before, after, key, entry = got
    if add:
        todo.add(*installed.add_entry(todo.had, path, before, after, key, entry, module="+".join(row.modules)), os.path.realpath(path))
        return
    unit, made = (installed._unit(kind, file=os.path.realpath(path), **what) for kind, what in (("entry", {"name": key}), ("file", {})))
    made = todo.had.get(installed.identity(made))
    ops = installed.taking_out_of_json(path, [unit, *[made] * bool(made)])
    todo.add([made] if made and ops[0].after is not None else [], ops, os.path.realpath(path))
    if not second:
        warn("no second Claude profile any more, but the former one may still have this checkout's hooks, skills, CLAUDE.md block "
             f"and shared memory: write its folder in {claude_account.conf('second-profile')} again and run my-unlink, then empty "
             "it and run this script")


def memory_part(todo, coming=()):
    """The Claude memory of this project, shared between both profiles only with share-memory. coming: the profiles that this
    same list makes."""
    what, source, link = claude_memory.to_link(TOP, coming)
    if what == "unshare":
        print(f"memory: {claude_account.conf('share-memory')} is gone: unsharing")
        todo.add([], installed.taking_out(installed._unit("memory", path=installed.spot(link), target=source)), link)
    elif what:
        unit, ops = installed.add_memory(todo.had, link, source, module="accounts")
        if what == "source":
            warn(f"{source} was missing (the shared memory pointed nowhere): it is created empty")
            ops = installed.add_folders({}, source)[1]
        todo.add([unit], ops, link)


def git_part(todo):
    """Two computers on one repo (fric pushes on its own): pull rebasing, local changes put aside meanwhile."""
    for key in installed.GIT:
        unit, ops = installed.add_git(todo.had, key)
        todo.add([unit] * bool(unit), ops)


def go_on():
    try:
        return input("Go on? [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def install(add, old, dry):
    app, claude, commands, codex = places()
    refusal = modules.worktree_refusal([claude, app, commands, preferences.config_dir()])
    if refusal:
        raise ValueError(refusal)
    with contextlib.nullcontext() if dry else installed.lock():     # a preview writes nothing, not even the lock
        if add:
            wrote = migrate(dry)
            try:
                install_locked(app, claude, commands, codex, old, dry)
            except (OSError, ValueError) as e:
                e.wrote, e.unguarded = wrote, unguarded(claude)
                raise
        else:
            ops = prune(app, commands)
            installed.refuse_blocked(ops)
            installed.show(ops)
            if not dry:
                installed.run(ops)


def install_locked(app, claude, commands, codex, old, dry):
    folders, second = profiles(claude), claude_account.second_profile()
    why = no_second()
    if why:
        warn(why)
    if second and not WINDOWS and not os.path.isdir(second):
        warn(f"the second Claude profile {second} does not exist: mkdir -p it and run this script again (it installs the guard "
             f"hooks there), then my-claude {claude_account.shown('second')} and /login")
    chosen = settings.decide(folders, dry)
    loaded, terminal = settings.load_record(), modules.at_terminal()
    first = loaded[0] == "missing" and not os.path.exists(modules.installed_path())
    part, had = settings.planned(folders, loaded, chosen), installed.known(loaded[1])
    rows = modules.here(chosen.rows, WINDOWS)

    def state(row):
        return modules.state(row, part.states)
    listed, fresh = listed_for(had, app) if WINDOWS else (), settings.told(loaded)
    todo, apart = Todo(had, terminal, listed, fresh), []
    done = main_part(todo, folders, rows, state, loaded[0] != "fine" or bool(listed), app, commands)
    if WINDOWS:
        own_settings(todo, app)
        list_for_before(todo, app)
    seed = installed.spot(os.path.join(app, "settings.json"))
    if first and not listed and os.path.isfile(seed) and seed not in todo.places:
        print(f"stays: {seed}: herdr's configuration, as you have it. The one of my-herdr, with the telemetry off, is in "
              + os.path.join(TOP, "herdr", "config", "settings.json"))
    menu_part(todo, rows, state, app)
    if old:
        todo.ops += prune(app, commands)
    if os.path.isdir(codex):
        apart.append(Apart(Todo(had, False, fresh=fresh, seen=todo.seen), "Codex does not get my-herdr's skills and rules"))
        codex_part(apart[-1].todo, rows, state, codex, done)
    apart += [Apart(Todo(had, False), text) for text in ("could not set how git pulls in this checkout",
                                                         "could not share the Claude memory between profiles")]
    git_part(apart[-2].todo)
    memory_part(apart[-1].todo, folders if WINDOWS else ())
    apart = list(unblocked(apart))
    every = [part, todo, *(a.todo for a in apart)]
    ops = settings.whole(loaded, [p for x in every for p in x.places], [u for x in every for u in x.units], part.states,
                         [*part.ops, *todo.ops, *(a for a in apart if a.todo.ops)],
                         [*map(settings.path_of, folders), *(os.path.join(f, "CLAUDE.md") for f in folders), os.path.join(codex, "AGENTS.md"),
                          os.path.join(app, "programs.json")])
    installed.refuse_blocked([op for op in ops if not isinstance(op, Apart)])
    changes = installed.show(flat(ops))
    if not changes:
        print("Nothing to change: all of it was already installed.")
    if dry:
        print("This was --dry-run: nothing was written.")
        return
    if installed.asks(flat(ops), first, terminal) and not go_on():
        raise ValueError("stopped there, as you said")
    installed.run(ops, lambda: settings.once_written(part, chosen))
    forget([a for a in apart if a.failed], had)
    settings.report(part, chosen)
    absent = [f"{name} ({what})" for name, what in (("claude", "Claude Code"), ("hc", "herdr")) if not shutil.which(name)]
    if absent:
        print(f"WARNING: not found on the PATH of this terminal: {' and '.join(absent)}. This project needs them: see the installation guide", file=sys.stderr)
    if not changes:
        return
    print(f"Installed for every Claude Code session of these profiles: {' '.join(folders)}\n"
          "the hooks, deny rules and skills of the modules that are on (the secrets-guard and publish-gate\n"
          "hooks too, unless it says above that the guards are off), and the my-herdr block of their CLAUDE.md (herdr rules).\n"
          f"What is installed: {installed.path()}. Undo with my-unlink.")


# ---------- Uninstalling ----------

def guards_for_bash(now):
    """The guards that protect Bash in these settings: a PreToolUse hook that covers it, of any checkout, whose script exists.
    Looked at in the settings, never in the record."""
    names = {name: name[:-len(".py")].replace("_", " ") for name in modules.hook_names(modules.load(), "guards")}

    def covers(matcher):
        try:
            return matcher in (None, "", "*") or re.fullmatch(str(matcher), "Bash") is not None
        except re.error:
            return False

    def words(command):
        try:
            return shlex.split(command)
        except ValueError:
            return command.split()
    return {names[name] for event, matcher, h in modules.hooks_of(now) if event == "PreToolUse" and covers(matcher)
            for w in words(str(h.get("command") or "").replace("\\", "/")) for name in [modules.script_name(w.rsplit("/", 1)[-1])]
            if name in names and os.path.isfile(os.path.expanduser(w))}


INSIDE = installed.INSIDE


def found(units, now, texts, folders, app, commands, codex):
    """What the record does not have and is of this checkout by the rule there was before it: what points here, the my-herdr
    block, our entry of the + menu and the shared memory. units: the ones of the record. now: {settings file: what it has}."""
    known = {installed.identity(u): u for u in units if u["kind"] in installed.IDENTITY}
    mine = {i: u for i, u in known.items() if u["checkout"] == REPO}
    out = []

    def add(kind, of=known, origin="unknown", **what):
        unit = installed._unit(kind, origin, **what)
        if installed.identity(unit) not in of:
            out.append(unit)
    paths = [os.path.join(d, name) for d in (app, *(os.path.join(app, x) for x in ("mods", "layouts", "themes")), commands,
                                            *(os.path.join(f, "skills") for f in folders)) if os.path.isdir(d) for name in sorted(os.listdir(d))]
    paths += [os.path.join(codex, "skills", r.name[len("codex:"):]) for r in modules.load() if r.kind == "skill" and r.name.startswith("codex:")]
    for path in map(installed.spot, paths):
        target = installed.link_at(path)
        if target and installed.leads(path, target, REPO):
            add("link", mine, path=path)
    for file, has in now.items():
        for event, matcher, h in modules.hooks_of(has):
            script, command = modules.command_script(h), h.get("command")
            if script and installed.points(command, REPO):
                add("hook", {i for i, u in mine.items() if u["kind"] != "hook" or "command" in u},
                    file=file, event=event, matcher=matcher, script=script, command=command)
        if installed.points(has.get("statusLine") or "", REPO):
            add("setting", mine, file=file, key="statusLine")
    for file, text in texts.items():
        if text is not None:
            add("block", origin="ours", file=file)
    got = claude_account.menu_change(os.path.join(app, "programs.json"), add=False)
    if got:
        add("entry", file=os.path.realpath(os.path.join(app, "programs.json")), name=got[2])
    if WINDOWS:
        for kind, what in before_record(app, commands):
            add(kind, origin="ours", **what)
    if not any(u["kind"] == "memory" for u in units):
        shared = claude_memory.to_unlink(REPO)
        if shared:
            add("memory", origin="ours", path=installed.spot(shared[1]), target=shared[0])
    return out


def before_record(app, commands):
    """[(kind, what)] of what a link.ps1 from before the record left on native Windows and is not a link: the launchers; and, if the
    app's mods are of this checkout, the layouts and keys.json of its list and the themes, the ones that are as this checkout
    has them, with that list."""
    out = [("file", {"file": path, "digest": installed.digest(data)}) for path, data in our_launchers(commands).items()]
    mods, listed = os.path.join(app, "mods"), installed.listed_before(app)
    links = [(p, installed.link_at(p)) for p in glob.glob(os.path.join(glob.escape(installed.spot(mods)), "*"))]
    if not listed or not any(target and installed.leads(p, target, REPO) for p, target in links):
        return out
    for folder, where in (("layouts", "layouts"), ("config", ""), ("themes", "themes")):
        for source in glob.glob(os.path.join(glob.escape(TOP), "herdr", folder, "*.json")):
            path, data = installed.spot(os.path.join(app, where, os.path.basename(source))), installed.read(source)
            if not regular(path) or installed.read(path) != data or path == installed.spot(os.path.join(app, "settings.json")):
                continue
            if folder == "themes":
                out.append(("file", {"file": path, "digest": installed.digest(data)}))
            elif os.path.normcase(path) in listed:
                out.append(("hardlink", {"path": path, "target": source, "digest": installed.digest(data), **installed.put_aside(path)}))
    return out + [("file", {"file": p, "digest": installed.digest(installed.read(p))}) for p in lists_of(app) if regular(p)]


def put_before(exact, units, app, commands):
    """Adds to the closed list what an older version of this checkout put and it does not have any more, if something else than the
    record says it too: a layout, our list; a launcher, what it runs; a .cmd, the launcher beside it, or that it is gone."""
    listed = installed.listed_before(app)
    layouts, folder = (installed.spot(os.path.join(p, "x"))[:-2] for p in (os.path.join(app, "layouts"), commands))
    for u in units:
        path = installed.where(u)
        if u["kind"] == "hardlink" and os.path.dirname(path) == layouts and os.path.normcase(path) in listed:
            exact["hardlink"].append(path)
        elif u["kind"] == "file" and os.path.dirname(path) == folder and marked(path) is not None:
            beside = path[:-4] if path.endswith(".cmd") else path
            if runs_this(marked(beside)) or installed.link_at(beside) is None:
                exact["file"].append(path)


def as_they_are(units, app, commands):
    """The units of the record on native Windows, once an older link.ps1 has run later. Of this checkout: it wrote its launchers and
    its lists again, and they are as much ours. Of another one: a .cmd has the same text in both, but the command is its."""
    again, out = {**our_launchers(commands), **{p: installed.read(p) for p in lists_of(app) if regular(p)}}, []
    for u in units:
        if u["kind"] == "file" and u["file"] in again:
            u = {**u, "digest": installed.digest(again[u["file"]])}
        elif u["kind"] == "file" and u["file"].endswith(".cmd") and marked(u["file"][:-4]) and not runs_this(marked(u["file"][:-4])):
            u = {**u, "digest": ""}
        out.append(u)
    return out


def block_of(path):
    """The text of our block in a file, or None. ValueError, with its name, if its markers are broken."""
    try:
        return installed.block_in(installed.read(path) or b"")
    except ValueError as e:
        raise ValueError(f"{path}: {e}")


def readable(path):
    """What a programs.json has; None if there is none or it cannot be read: what is in it stays."""
    try:
        got = json.loads(installed.read(path).decode("utf-8-sig"))
        return got if isinstance(got, dict) else None
    except (AttributeError, ValueError):
        return None


class Leftover(installed.Link):
    """A temporary file of modules.replace that a run cut short left. It goes as a link does: it is never written nor followed,
    and there is nothing to put back. The same run may have taken it away by then."""
    def describe(self):
        return [f"- {installed.shown(self.path)} (left by a run that was cut short)"]

    def do(self):
        modules.remove_leftover(self.path)

    def undo(self):
        pass


def leftovers(files, links=()):
    """What a run cut short left beside these files, and beside their .bak, and beside these links: only those exact names. It may
    have what the person's file has."""
    paths = dict.fromkeys([os.path.realpath(p) + ".my-herdr-tmp" for f in files for p in (f, f + ".bak")]
                          + [installed.spot(p) + ".my-herdr-tmp" for p in links])
    return [Leftover(p, "", None) for p in paths if os.path.lexists(p) and (installed.link_at(p) or not os.path.isdir(p))]


def closing(loaded, left, folders, ops, source, roots):
    """The operations on the record, once these units are the only ones left in it, and on our folders: the empty ones go.
    With nothing left, the record goes too."""
    if loaded[0] != "fine":     # there is none, or it stays: it cannot be read, or a newer my-herdr wrote it
        return []
    gone = [] if left else [installed.Write(installed.path(), loaded[2], None, [f"- {installed.shown(installed.path())}"])]
    names = installed.left_in(folders, [*ops, *gone])
    fates = [(u, installed.fate(u, names[u["path"]], REPO, source, roots)) for u in sorted(folders, key=lambda u: -len(u["path"]))]
    if left:
        units = installed.ordered([*left, *(u for u, what in fates if what == "keep")])
        checkouts = {c: x for c, x in loaded[1]["checkouts"].items() if any(u["checkout"] == c for u in units)}
        gone = [op for part in installed.save(loaded, {**loaded[1], "checkouts": checkouts, "units": units}) for op in part]
    out = [op for u, what in fates if what == "remove" for op in installed.taking_out(u)]
    # The record goes after them, or a run cut short would leave folders nobody knows about; not the ones it is in.
    around = [op for op in out if installed.below(installed.path(), op.path)]
    return [*(op for op in out if op not in around), *gone, *around]


def dead(unit):
    """Whether a unit is of a checkout that is no longer on disk and there is nothing of it."""
    if unit["kind"] not in installed.IDENTITY or unit["checkout"] == REPO or os.path.isdir(unit["checkout"]):
        return False
    return unit["kind"] == "git" or nothing_left(unit)


def nothing_left(unit):
    """Whether there is nothing of a unit for sure: not if its place cannot be read, nor if what was the person's is still beside it."""
    file = unit["file"] if unit["kind"] in INSIDE or unit["kind"] == "file" and "digest" not in unit else None
    try:
        with contextlib.suppress(FileNotFoundError, NotADirectoryError):
            os.lstat(installed.where(unit))
        has = readable(file) if file and unit["kind"] != "block" else None
        if file and os.path.lexists(file) and unit["kind"] != "block" and has is None:
            return False
        return installed.current(unit, has) is None and not installed.aside(unit)
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return False


def still(others, folders, theirs):
    """(the units that stay in the record, our folders). A checkout that only has folders there, or what was the person's, is not
    installed any more: its folders are ours to clean. theirs: what was the person's where this run does not look: it is known
    while something of a my-herdr stays."""
    live = {u["checkout"] for u in others if u["kind"] != "folder" and u["origin"] != "there"}
    folders = folders + [{**u, "checkout": REPO} for u in others if u["kind"] == "folder" and u["checkout"] not in live]
    return [u for u in others + theirs if u["kind"] != "folder" or u["checkout"] in live] if live else [], folders


def of_another(unit, now):
    """Whether what is in the place of a link, a hook or a status line of ours is another checkout's: it installed later."""
    if unit["kind"] == "link" and "target" not in unit:
        return False
    if unit["kind"] == "link":
        source = os.path.relpath(unit.get("target", ""), REPO).replace("\\", "/")
        return bool(now) and installed.of_a_checkout(unit["path"], now, source)
    if WINDOWS and unit["kind"] == "file":      # a launcher
        path = unit["file"][:-4] if unit["file"].endswith(".cmd") else unit["file"]
        return marked(path) is not None and not runs_this(marked(path))
    ours = unit["kind"] == "hook" or unit.get("key") == "statusLine" and settings.our_status_line(now)
    return ours and not installed.points(now, REPO)


def uninstall(force, dry):
    with contextlib.nullcontext() if dry else installed.lock():
        uninstall_locked(force, dry)


def uninstall_locked(force, dry):
    app, claude, commands, codex = places()
    loaded, source, rows = installed.load(), settings.ours(), modules.load()
    if loaded[0] in ("broken", "newer"):
        warn(f"{installed.path()} " + ("cannot be read" if loaded[0] == "broken" else "was written by a newer my-herdr")
             + ": only what points to this checkout is taken out, and that file stays")
    folders = [f for f in profiles(claude) if os.path.isdir(f)]
    names, now = {}, {}      # {settings file: the name the person knows it by}, {settings file: what it has}
    for f in folders:
        file = os.path.realpath(settings.path_of(f))
        if os.path.exists(file) and file not in now:
            names[file], now[file] = settings.path_of(f), modules.read_settings(f)
    written = [*(os.path.join(f, "CLAUDE.md") for f in folders), os.path.join(codex, "AGENTS.md")]
    texts = {os.path.realpath(p): block_of(p) for p in written}
    linked = {os.path.realpath(p) for p in written if os.path.islink(p)}
    programs = os.path.realpath(os.path.join(app, "programs.json"))
    # The folders inside them too: each one may be a link to another place, such as the person's dotfiles.
    roots = [app, commands, codex, preferences.config_dir(), *folders, *now, *texts, programs,
             *(os.path.join(app, name) for name in ("mods", "layouts", "themes")), *(os.path.join(f, "skills") for f in (*folders, codex))]

    record = loaded[1]["units"]
    mine = [u for u in record if u["kind"] in installed.IDENTITY and u["checkout"] == REPO and "window" not in u]
    others = [u for u in record if u not in mine and not dead(u)]
    installed.refuse_lost(loaded[1], [u for u in record if u not in others])
    mine = [u for u in mine if installed.within(u, roots) or not nothing_left(u)]       # a run cut short had taken those out
    # The settings of a profile are never taken out whole by a digest, whatever name leads to them.
    profile = {settings.path_of(f) for f in (claude, claude_account.WORK, claude_account.second_profile()) if f}
    profile = {os.path.normcase(os.path.realpath(p)) for p in (*profile, *now, *(u["file"] for u in record if u["kind"] == "hook"))}
    exact = {"hardlink": hard_links(app), "file": [p for p in whole_files(app, commands) if os.path.normcase(os.path.realpath(p)) not in profile],
             "memory": [f[1] for f in map(claude_memory.folders, {TOP, REPO}) if f]}
    if WINDOWS:
        put_before(exact, mine, app, commands)
    try:
        units = found(mine + others, now, texts, folders, app, commands, codex)
    except (AttributeError, TypeError, KeyError) as e:
        raise ValueError(f"the settings of a profile have a shape this does not know ({e!r})")
    # One of ours from before the record, without its command: found() gives it with the one there is.
    mine = [u for u in mine if u["kind"] != "hook" or "command" in u or installed.identity(u) not in {installed.identity(x) for x in units}]
    mine = as_they_are(mine, app, commands) if WINDOWS else mine
    once = {}       # two folders may be one, through a link, and somebody may have edited the record
    for u in mine + units:
        once.setdefault(installed.identity(u), u)
    units = list(once.values())
    inside = {}
    for u in units:
        if u["kind"] in INSIDE and u["kind"] != "block" or u["kind"] == "file" and "digest" not in u:
            inside.setdefault(u["file"], []).append(u)
    has = {file: now[file] if file in now else readable(file) for file in inside}

    def inside_out(file, confirmed):
        """[(unit, its fate)] of a settings file. The guards count as confirmed: whether one is lost is asked below."""
        out = [(u, installed.fate(u, installed.current(u, has[file]), REPO, source, roots, confirmed or u["kind"] == "hook"))
               for u in inside[file] if u["kind"] != "file"]
        left = None if has[file] is None else installed.without(has[file], [u for u, what in out if what == "remove"])
        return out + [(u, installed.fate(u, left, REPO, source, roots)) for u in inside[file] if u["kind"] == "file"], left
    lost, deny = [], []
    for file in inside:         # of any profile: also one that is not of this run
        if has[file] is not None:
            got, after = inside_out(file, True)
            missing, name = guards_for_bash(has[file]) - guards_for_bash(after), names.get(file, file)
            rules = sum(what == "remove" and u["kind"] == "rule" and u["list"] == "deny" for u, what in got)
            lost += [(name, sorted(missing))] * bool(missing)
            deny += [f"{name}: {rules} deny rules"] * bool(rules)
    if lost and not force:
        raise ValueError("; ".join(f"after removing this checkout's hooks, {file} would have no {' and no '.join(missing)}" for file, missing in lost)
                         + ". If that is what you want: my-unlink --force, which first asks a person to type a code "
                         "(my-unlink --force --dry-run only shows what would go)")
    confirmed, asked = False, [*(f"{file}: {' and '.join(missing)}" for file, missing in lost), *deny]
    if force and asked:
        if dry:
            print("taking the guards and their deny rules out asks for a code first")
        confirmed = dry or modules.confirm_guards_off(asked)
        if confirmed is False or lost and not confirmed:
            raise ValueError("--force would leave these profiles without guards, and that needs a person who types the code at a "
                             "terminal (not an agent):\n  " + "\n  ".join(asked))
    fates, settings_ops, ops, copies, left = [], [], [], [], {}
    for file in inside:
        got, left[file] = inside_out(file, bool(confirmed))
        fates += got
        out = [u for u, what in got if what == "remove"]
        (settings_ops if file in now else ops).extend(installed.taking_out_of_json(file, out) if out else [])
    ours = [u for u in units if u["kind"] == "folder"]
    memory = Todo({}, False)
    # A block from before its digest was written down may have something the person wrote in it: a copy stays.
    known_as = {os.path.realpath(p): p for p in written}
    unsure = {u["file"]: known_as.get(u["file"], u["file"]) for u in units if u["kind"] == "block" and "digest" not in u}
    kept = {installed.spot(p + ".bak") for p in unsure.values()}
    for u in units:
        if u["kind"] == "folder" or any(u is x for part in inside.values() for x in part) \
                or u["kind"] == "copy" and u["file"] in kept:
            continue
        what = installed.fate(u, installed.current(u), REPO, source, roots, exact=exact)
        if what == "keep" and u["kind"] in exact and u["origin"] == "ours" and u["checkout"] == REPO and installed.within(u, roots):
            what = "odd"
        fates.append((u, what))
        if what == "remove":
            if u["kind"] == "block" and u["file"] in linked:       # the person's link to it stays, so it does too
                u = {**u, "created": False}
            out = installed.taking_out(u)
            if u["kind"] == "block" and u["file"] in unsure:
                path = unsure[u["file"]]
                out = [installed.Write(path, op.before, op.after, [f"{line} (what it had is kept in {installed.shown(path)}.bak)" for line in op.lines], copy=True)
                       for op in out]
            {"copy": copies, "memory": memory.ops}.get(u["kind"], ops).extend(out)
    if not any(u["kind"] == "link" and what == "remove" for u, what in fates):
        print(f"unlink: warning: no link pointed into {REPO}", file=sys.stderr)
    mods, hooks = modules.installed_path(), modules.hook_names(rows)
    ops = [*ops, *[Apart(memory, "could not unshare the Claude memory")] * bool(memory.ops), *settings_ops, *copies]
    ops += leftovers([*map(settings.path_of, folders), *written, os.path.join(app, "programs.json"), os.path.join(app, "settings.json"),
                      mods, installed.path(), *map(claude_account.conf, ("second-profile", "share-memory")),
                      *(u.get("file") or u["path"] for u in units if WINDOWS and u["kind"] in ("file", "hardlink"))],
                     [u["path"] for u in units if WINDOWS and u["kind"] == "link"])
    # The record is still of use for these: my-unlink can take them out later.
    elsewhere = [u for u in units if u["checkout"] == REPO and u["origin"] == "ours" and u["kind"] != "folder" and not installed.within(u, roots)]
    others += elsewhere + [u for u, what in fates if what == "keep" and any(u is x for x in mine) and u["origin"] == "ours"
                           and u["kind"] == "rule" and u["list"] == "deny" and installed.within(u, roots)]
    others, ours = still(others, ours, [u for u in mine if u["origin"] == "there" and not installed.within(u, roots)])
    # Which modules are installed is said until the record goes (without one, until something of ours does) or while a hook is left.
    if os.path.exists(mods) and (not others if loaded[0] == "fine" else any(what == "remove" for _, what in fates)) \
            and not any(modules.scripts_in(left.get(file, now[file])) & hooks for file in now):
        ops.append(installed.Write(mods, installed.read(mods), None, [f"- {installed.shown(mods)}"]))
    journey, ours_too = update.load()       # there is nothing to go back to any more; one half done still has the checkout to put back
    if journey == "done" and os.path.realpath(ours_too["checkout"]) == os.path.realpath(REPO):
        ops.append(installed.Write(update.path(), installed.read(update.path()), None, [f"- {installed.shown(update.path())}"]))
    ops += closing(loaded, others, ours, flat(ops), source, roots)
    fates = [(u, "another" if what == "changed" and of_another(u, installed.current(u, has.get(u.get("file")))) else what) for u, what in fates]
    files = [p for p in (*exact["file"], *exact["hardlink"]) if installed.below(p, app) and p not in lists_of(app)]
    old = os.path.join(app, "layouts", "mi.json")       # of the old mi-herdr, if its list says so
    files += [old] * (os.path.normcase(installed.spot(old)) in installed.listed_before(app))
    installed.refuse_blocked(flat(ops))
    installed.show(flat(ops))
    if not dry:
        installed.run(ops)
        folders_left(ops)
    for line in staying(fates, others, elsewhere, app, folders, source):
        print(line)
    nobodys(files, others + [u for u, what in fates if what != "keep" or u["origin"] != "unknown"])
    if dry:
        print("This was --dry-run: nothing was removed.")
    elif flat(ops):
        print("Uninstalled. Start again the Claude Code sessions that are open: they still have the old settings.")


NAMES = {"hook": "the {event} hook {script} in {file}", "setting": "{key} in {file}", "entry": "the + menu entry {name} in {file}",
         "rule": "the {list} rule {rule} in {file}", "git": "{key} in the git configuration of {checkout}",
         "block": "the my-herdr block in {file}"}


def folders_left(ops):
    for op in flat(ops):
        if isinstance(op, installed.Folder) and op.left:
            print(f"stays: {installed.shown(op.path)}: {op.left}")


def nobodys(files, known):
    """Says which copies are still there that nobody knows whose they are: from before the record, or the person's. known: units."""
    names = {os.path.normcase(installed.spot(installed.where(u))) for u in known if u["kind"] in installed.IDENTITY}
    for path in files:
        if os.path.normcase(installed.spot(path)) in names:
            continue
        if regular(path):
            print(f"stays: {path}: a copy that may be yours")
        for beside in sorted(glob.glob(glob.escape(path) + ".before-my-herdr*")):       # an older link.ps1 left it there
            print(f"stays: {beside} (a copy of yours)")


def outer(units):
    """The folders these units are in, without the ones that are inside another."""
    paths = {installed.where(u) if u["kind"] == "folder" else os.path.dirname(installed.where(u)) for u in units if u["kind"] in installed.IDENTITY}
    return ", ".join(sorted(p for p in paths if not any(p != x and installed.below(p, x) for x in paths)))


def staying(fates, others, elsewhere, app, folders, source):
    """The lines that say what is left, and where; and, if the record stays, why. elsewhere: the units of this checkout that are
    in no place of this run."""
    another = sum(what == "another" for _, what in fates)
    if another:
        yield f"stays: {another} links and hooks of ours that another checkout of my-herdr has replaced with its own"
    for u, what in fates:
        if what == "odd":
            yield f"stays: {installed.where(u)}: not something that this checkout puts there"
        if u["kind"] in ("copy", "hardlink") or u["kind"] == "file" and "digest" in u:      # what was theirs and does not come back
            beside = sorted(glob.glob(glob.escape(installed.where(u)) + ".before-my-herdr*"))
            for path in [installed.where(u)] * (u["kind"] == "copy" and u["origin"] == "there" and "time" not in u) + beside:
                if os.path.lexists(path) and not (what == "remove" and path == u.get("copy")):
                    yield f"stays: {path} (a copy of yours)"
        if what == "changed":
            name = NAMES.get(u["kind"], "{file}" if "file" in u else "{path}").format(**u)
            herdr = u.get("file") == installed.spot(os.path.join(app, "settings.json"))
            yield f"stays: {name}: " + ("it is herdr's configuration" if herdr else "it is not as my-herdr left it")
    deny = {}
    for u, what in fates:
        if what == "keep" and u["kind"] == "rule" and u["list"] == "deny" and u["origin"] != "there" and not any(u is x for x in elsewhere):
            deny.setdefault((u["file"], u["origin"] == "ours", installed.installable(u, source)), []).append(u["rule"])
    for (file, ours, known), rules in deny.items():
        yield f"stays: {len(rules)} deny rules in {file}: " + (
            "they may be yours" if not ours else "my-unlink --force takes them out (it asks for a code)" if known else
            "another version of my-herdr put them, and this version does not know them. If you do not want them, take them out by hand: " + ", ".join(rules))
    state, journey = update.load()
    if state in ("half", "broken", "newer"):
        yield f"stays: {update.path()}: " + (f"an update of {journey['checkout']} was left half done, and my-update puts that checkout back" if journey
                                             else "it cannot be read")
    if any("window" in u for u in others):
        yield f"stays: {installed.path()}, until the Windows app's folder is cleaned too"
    checkouts = {u["checkout"] for u in others if u["origin"] != "there"} - {REPO}
    if any(map(os.path.isdir, checkouts)):
        yield f"stays: {installed.path()}: another checkout of my-herdr is installed"
    for checkout in sorted(c for c in checkouts if not os.path.isdir(c)):
        if any(u["checkout"] == REPO and what == "remove" and u["kind"] != "folder" for u, what in fates):      # that one was installed
            yield (f"stays: {installed.path()}: {checkout} is no longer on disk, and this checkout does not have what it put: take it out by hand: "
                   + ", ".join(sorted(installed.where(u) for u in others if u["checkout"] == checkout and u["kind"] != "folder")))
            continue
        yield (f"stays: {installed.path()}: {checkout} is no longer on disk, and what it put is still in "
               + outer(u for u in others if u["checkout"] == checkout) + f": scripts/{'link.ps1' if WINDOWS else 'link.sh'} of a checkout that is, "
               "and then its my-unlink, take it out")
    if elsewhere:
        yield (f"stays: {installed.path()}: it has what this checkout put in {outer(elsewhere)}, where this run does not look: run my-unlink with the "
               "HERDR_APP_HOME, CLAUDE_CONFIG_DIR, CODEX_HOME or second profile of then")
    elif deny and any(u["checkout"] == REPO for u in others):
        yield f"stays: {installed.path()}, which knows that those deny rules are ours"
    home, config, notes = os.path.expanduser("~"), preferences.config_dir(), preferences.here()
    second = claude_account.second_profile()
    for path, what in ((config, "your choices"), (notes.root, "your notes"),
                       (os.path.join(home, ".cache", "my-herdr"), "cache"), (os.path.join(home, ".local", "state", "my-herdr"), "state"),
                       (os.path.join(os.path.dirname(config), ENVIRONMENT), "the PATH of the systemd user services"),
                       *((p, "a copy of a Claude memory, from when it was shared") for f in {*folders, claude_account.WORK, second or claude_account.WORK}
                         for p in sorted(glob.glob(os.path.join(glob.escape(f), "projects", claude_memory.project_key(REPO), "memory.bak-*"))))):
        if path and os.path.exists(path):
            yield f"stays: {path} ({what})"


# ---------- From one version to another ----------
# An installer takes out what is off or retired, not what it never heard of: a link, a hook or a rule that only the other version
# has would stay, and a hook without its script stops every session. my-update calls this around the installer.

SETTINGS = ("hook", "rule", "setting")      # what is in the settings of a profile


def put_by(commit, app, commands, codex, folders):
    """What the version at a commit puts, whatever the modules: the paths, the settings of settings.my-herdr.json and the scripts
    of its guards. Read from git: its files may not be here."""
    def show(name):
        return update.git("show", f"{commit}:{name}")
    rows = [f for f in (line.rstrip("\r").split("\t") for line in show("scripts/modules.tsv").splitlines()) if len(f) == 5 and f[0][:1] != "#"]
    paths = []
    for _, kind, name, _, _ in rows:
        if kind == "skill" and name.startswith("codex:"):
            paths.append(os.path.join(codex, "skills", name[len("codex:"):]))
        elif kind == "skill":
            paths += [os.path.join(f, "skills", name) for f in folders]
        elif kind in ("mod", "command"):
            paths.append(os.path.join(app, "mods", name) if kind == "mod" else os.path.join(commands, name))
            paths += [paths[-1] + ".cmd"] * (WINDOWS and kind == "command")
    for name in update.git("ls-tree", "--name-only", commit, "herdr/layouts/", "herdr/themes/", "herdr/config/").splitlines():
        if name.endswith(".json"):
            folder, name = name.split("/")[1:]
            paths.append(os.path.join(app, *([] if folder == "config" else [folder]), name))
    paths += lists_of(app) if WINDOWS else []       # they stay until my-unlink, whatever the version
    return ({os.path.normcase(installed.spot(p)) for p in paths}, json.loads(show("claude/settings.my-herdr.json")),
            {f[2] for f in rows if f[1] == "hook" and "guards" in f[0].split("+")}, any(f[1:3] == ["command", "my-claude"] for f in rows))


def make_way(commit):
    """Takes out what only the other version of an update put, and brings back what it replaced. What the person changed stays,
    and it says so. Before the checkout is at that commit, only what is not in the settings of a profile. Once it is, and its
    installer has run, the rest, in one step for each file, and only with every guard of that version there. Going back,
    what there was before the update also stays; and what was not there goes, our deny rules too.
    The two versions read one record. The day its format changes, the later one writes here the one that the other reads."""
    state, journey = update.load()
    back = bool(journey) and commit == journey["from"]["commit"]
    if state != "half" and not (state == "done" and back):      # done: by hand (by_hand), once the installer of the version of before has run
        raise ValueError("--make-way is a step of my-update, and there is no update half done")
    update.TOP = top = journey["checkout"]
    checkout, there = top.replace("\\", "/"), update.git("rev-parse", "HEAD").strip() == commit
    if state == "done" and not there:
        raise ValueError(f"that update has ended, and {top} is not in the version of before: {update.path()} says what to run first")
    app, claude, commands, codex = places()
    folders = [f for f in profiles(claude) if os.path.isdir(f)]
    versions = {journey[w]["commit"]: put_by(journey[w]["commit"], app, commands, codex, folders) for w in ("from", "to")}
    paths, wanted, guards, menu = versions[commit]
    hooks = {(event, matcher, modules.command_script(h)) for event, matcher, h in modules.hooks_of(wanted)}
    # What any of the two may have put: a record that somebody edited may name anything else.
    both = [v[1] for v in versions.values()]
    source = {**both[0], **both[1], **{part: {kind: [r for s in both for r in s[part].get(kind, [])] for kind in {*both[0][part], *both[1][part]}}
                                       for part in ("permissions", "remove")}}
    settings_files = {os.path.realpath(settings.path_of(f)) for f in folders}
    known = {p for v in versions.values() for p in v[0]} - {os.path.normcase(p) for p in settings_files}
    with installed.lock():
        loaded = installed.load()
        if loaded[0] == "missing":
            return
        if loaded[0] != "fine":
            raise ValueError(f"{installed.path()} cannot be read by this version")
        installed.refuse_lost(loaded[1], then="run my-update again")
        before = installed.known(installed.joined(json.loads(journey["before"]["record"] or '{"units": []}')))
        roots = [app, commands, codex, preferences.config_dir(), *folders, *settings_files, os.path.realpath(os.path.join(app, "programs.json")),
                 *(os.path.join(app, name) for name in ("mods", "layouts", "themes")), *(os.path.join(f, "skills") for f in (*folders, codex)),
                 *(os.path.realpath(os.path.join(f, name)) for f, name in (*((f, "CLAUDE.md") for f in folders), (codex, "AGENTS.md")))]

        def stays(u):
            old, kind = before.get(installed.identity(u)), u["kind"]
            if back and old and (there or all(u.get(k) == old.get(k) for k in ("was", "copy"))):
                return True
            if kind in SETTINGS:
                if not there:
                    return True
                if kind == "hook":
                    return (u["event"], u["matcher"], u["script"]) in hooks
                return u["key"] in wanted if kind == "setting" else u["rule"] in wanted["permissions"].get(u["list"], [])
            if back and not there:
                return False
            if kind == "entry":
                return menu
            return os.path.normcase(installed.where(u)) in paths if kind in ("link", "hardlink", "file") else not back
        ours = [u for u in loaded[1]["units"] if u["kind"] in installed.IDENTITY and u["kind"] not in ("git", "memory", "folder", "copy")
                and u["checkout"] == checkout and u["origin"] == "ours" and "window" not in u and not (u["kind"] == "file" and "digest" not in u)]
        out = [u for u in ours if not stays(u)]
        exact = {kind: [installed.where(u) for u in out if u["kind"] == kind and os.path.normcase(installed.where(u)) in known] for kind in ("file", "hardlink")}
        ops, gone, files = [], [], {}
        for u in out:
            file = u["file"] if u["kind"] in (*SETTINGS, "entry") else None
            if file and file not in files:
                files[file] = [(readable(file) if os.path.exists(file) else {}), []]
            if file and files[file][0] is None:
                raise ValueError(f"{file} cannot be read as JSON")
            what = "keep" if u["kind"] == "rule" and u["list"] == "deny" and not back else \
                installed.fate(u, installed.current(u, files[file][0] if file else None), checkout, source, roots, confirmed=True, exact=exact)
            if what in ("remove", "gone"):
                gone.append(u)
            else:
                name = NAMES.get(u["kind"], "{file}" if "file" in u else "{path}").format(**u)
                print(f"stays: {name}: only the other version has it" + ("" if what == "keep" else ", and it is not as my-herdr left it"))
            if what == "remove" and file:
                files[file][1].append(u)
            elif what == "remove":
                ops += installed.taking_out(u)
        for file, (has, units) in files.items():
            left = installed.without(has, units)
            missing = guards - modules.scripts_in(left) if any(u["kind"] == "hook" for u in units) and guards_of(has, versions) else ()
            if missing:
                raise ValueError(f"{file} does not have the guards of that version yet ({', '.join(sorted(missing))}): the ones there are stay")
            made = [u for u in loaded[1]["units"] if u["kind"] == "file" and "digest" not in u and u["file"] == file and u["checkout"] == checkout
                    and back and installed.identity(u) not in before]
            ops += installed.taking_out_of_json(file, units + made) if units else []
            gone += made if left == {} else []
        new = [u for u in loaded[1]["units"] if u["kind"] == "folder" and u["checkout"] == checkout and u["origin"] == "ours"
               and back and installed.identity(u) not in before]
        names = installed.left_in(new, ops)
        for u in sorted(new, key=lambda u: -len(u["path"])):
            what = installed.fate(u, names[u["path"]], checkout, source, roots)
            if what in ("remove", "gone"):
                gone.append(u)
                ops += installed.taking_out(u) if what == "remove" else []
        dropped = {installed.identity(u) for u in gone}
        first, last = installed.save(loaded, {**loaded[1], "units": [u for u in loaded[1]["units"] if installed.identity(u) not in dropped]})
        ops = [*first, *ops, *last]
        installed.refuse_blocked(ops)
        installed.show(ops)
        installed.run(ops)


def guards_of(has, versions):
    """The scripts of the guards, of any of these versions, that some settings call."""
    return modules.scripts_in(has) & {name for v in versions.values() for name in v[2]}


# ---------- The Windows app's folder, from WSL ----------
# PowerShell puts and removes what is there. Its links into this checkout are recognised by where they point; the record only has
# the rest: the copies (themes, settings.json) and the file of the person's that a link replaced. Marked "window".

def window(app, out, command):
    ran = []

    def call():
        ran.append(subprocess.call(command))
        return ran[0]
    try:
        with installed.lock():
            loaded = installed.load()
            fine = loaded[0] == "fine" and os.path.isdir(app)       # if not, there is nothing to write it down in: as always
            if not out:
                return window_in(loaded, app, call) if fine else call()
            if not call() and os.path.isdir(app):
                if fine:
                    window_out(loaded, app)
                nobodys(whole_files(app) + app_links(app), loaded[1]["units"])
            return ran[0]
    except (OSError, ValueError, installed.NotRestored) as e:
        print(f"ERROR: {e}\nmy-herdr: the command that changes the Windows app's folder "
              + ("ran, but not what comes after it" if ran else "did not run"), file=sys.stderr)
        return 1


def regular(path):
    return os.path.isfile(path) and not os.path.islink(path)


def window_in(loaded, app, call):
    had, units, aside = installed.known(loaded[1]), [], {}

    def unit(kind, **what):
        new = installed._unit(kind, **what, window=True)
        return new, had.get(installed.identity(new))

    def write_down(loaded, units, drop=()):
        names = {installed.identity(u) for u in units} | {*drop}
        units = units + [u for u in loaded[1]["units"] if installed.identity(u) not in names]
        first, last = installed.save(loaded, {**loaded[1], "units": installed.ordered(units)})
        installed.run([*first, *last])
    themes = {os.path.join(installed.spot(app), "themes", os.path.basename(f)): installed.digest(installed.read(f))
              for f in glob.glob(os.path.join(glob.escape(TOP), "herdr", "themes", "*.json"))}
    linked = {os.path.join(installed.spot(app), folder, os.path.basename(f)): f for folder, where in (("layouts", "layouts"), ("", "config"))
              for f in glob.glob(os.path.join(glob.escape(TOP), "herdr", where, "*.json")) if os.path.basename(f) != "settings.json"}
    seed = os.path.join(installed.spot(app), "settings.json")
    there = {p: installed.digest(installed.read(p)) for p in (*themes, *linked, seed) if regular(p)}
    backs = {path: installed.free(path + ".before-my-herdr") for path in linked}        # where PowerShell will leave what is there
    for path, digest in themes.items():     # a theme with our name that is not ours: PowerShell would write over it
        old = unit("file", file=path)[1]
        if path in there and there[path] != digest and there[path] not in ((old or {}).get("digest"), (old or {}).get("earlier")):
            aside[path] = installed.free(path + ".before-my-herdr")
    if aside:       # written down first: a cut later leaves nothing that nobody knows about
        ops = [installed.Move(path, copy, [f"backup: {copy}"]) for path, copy in aside.items()]
        installed.refuse_blocked(ops)
        write_down(loaded, [{**unit("file", file=path)[0], "digest": themes[path], "copy": copy, **installed._first_copy(unit("file", file=path)[1])}
                            for path, copy in aside.items()])
        loaded = installed.load()
        installed.run(ops)
        print("\n".join(op.lines[0] for op in ops))
    try:
        code = call()
    finally:
        for path, copy in aside.items():
            if not os.path.lexists(path):
                os.replace(copy, path)
    for path in (*themes, seed):
        new, old = unit("file", file=path)
        now = installed.digest(installed.read(path)) if regular(path) else None
        if old and (path == seed or now != themes[path]):
            units.append(old)
        elif now and (path not in there or path in aside or old) and now == themes.get(path, now):
            units.append({**new, "digest": now, **({"copy": aside[path]} if path in aside else {}), **installed._first_copy(old)})
    for path, source in linked.items():
        new, old = unit("link", path=path, target=source, copy=backs[path])
        if old or path in there and not regular(path) and regular(new["copy"]):
            units.append(old or new)
    try:
        write_down(loaded, units, [installed.identity(unit("file", file=path)[0]) for path in aside])
    except (OSError, ValueError, installed.NotRestored) as e:
        warn(f"what is in the Windows app's folder was not written down: {e}")
    return code


def window_out(loaded, app):
    source, ops, left, exact = settings.ours(), [], [], {"file": whole_files(app)}
    for u in loaded[1]["units"]:
        if "window" not in u or u["checkout"] != REPO:
            left.append(u)
            continue
        path = installed.where(u)
        if not installed.within(u, [app]) or os.path.islink(path):
            left.append(u)
        elif u["kind"] == "link":
            back = u.get("copy", "")
            if back.startswith(path + ".before-my-herdr") and regular(back) and not os.path.lexists(path):
                ops.append(installed.Move(back, path, [f"+ {path}: what there was before, from {back}"]))
        elif installed.fate(u, installed.current(u), REPO, source, [app], exact=exact) == "remove":
            ops += installed.taking_out(u)
        elif os.path.exists(path):
            print(f"stays: {path}: it is not as my-herdr left it" + " (herdr's configuration)" * path.endswith("settings.json"))
    ours = [u for u in left if u["kind"] == "folder" and u["checkout"] == REPO]
    ops += closing(loaded, [u for u in left if u not in ours], ours, ops, source, [preferences.config_dir(), *places()])
    installed.refuse_blocked(ops)
    installed.show(ops)
    installed.run(ops)
    folders_left(ops)


def main(argv):
    half = update.notice()
    if half:
        warn(half)
    if argv[:1] == ["--window"] and len(argv) > 2:
        out = argv[2] == "--unlink"
        return window(argv[1], out, argv[3 if out else 2:])
    out = "--unlink" in argv
    if argv[:1] == ["--make-way"] and len(argv) == 2 and re.fullmatch("[0-9a-f]{40,64}", argv[1]):
        try:
            make_way(argv[1])
        except (OSError, ValueError, KeyError, TypeError, AttributeError, update.Stop, installed.NotRestored) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        return 0
    wrong = [a for a in argv if a not in (("--unlink", "--force", "--dry-run") if out else ("--add", "--prune", "--dry-run"))]
    if wrong:
        print(f"unknown option: {wrong[0]}\n" + __doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    dry, nothing = "--dry-run" in argv, "nothing was removed" if out else "nothing was changed"
    try:
        if out:
            uninstall("--force" in argv, dry)
        else:
            both = "--add" not in argv and "--prune" not in argv
            install("--add" in argv or both, "--prune" in argv or both, dry)
    except installed.NotRestored as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        if getattr(e, "wrote", None):       # migrate(), before the list
            nothing = f"nothing else was changed (it had written {', '.join(e.wrote)})"
        open_ = isinstance(e, PermissionError) and e.filename and installed.held(e.filename) == installed.HELD    # not even to read
        why = f"{installed.HELD}: {installed.shown(e.filename)}. Close that program and run the installer again" if open_ else e
        why = str(why).replace("run the installer again", "run my-unlink again") if out else why
        print(f"ERROR: {why}\nmy-herdr: {nothing}", file=sys.stderr)
        if getattr(e, "unguarded", None):
            print(f"my-herdr: there are no guards yet in {', '.join(e.unguarded)}: until this is solved, nothing stops an agent there "
                  "from reading a secret or publishing", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):      # a pipe on Windows is cp1252: never die printing a name
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="backslashreplace", line_buffering=True)
    sys.exit(main(sys.argv[1:]))

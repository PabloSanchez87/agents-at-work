#!/usr/bin/env -S python3 -I
"""my-update: takes this installation of my-herdr to a released version, and back.

  my-update                to the last version
  my-update --check        which version is in place, which is the last one, and its notes. It only brings the tags
  my-update --to v0.2.0    to that one: also an older one, or one with a suffix (-rc1)
  my-update --back         to the one there was before the last update, if nothing has changed since

It is for who follows versions: who works on the code goes on with git pull and the installer. A version is a tag of origin,
and updating runs what it has: it shows the address, the notes and the open sessions, and asks. Before anything changes, the new
version is installed in a temporary home folder: if it does not work on this computer, that is the end. If it fails later, it
goes back by itself. If it is cut short (the terminal is closed, the power goes), my-update says so the next time, and goes back
or ends it. It never touches a file of yours: with one in the way, or edited, it stops and says which.
It needs a person at a terminal (not --check).
Exit: 0 ok, 1 nothing was changed, or it went back, or it says what is half done, 2 usage."""
import contextlib, glob, hashlib, json, os, re, shlex, shutil, signal, subprocess, sys, tempfile, time, unicodedata

TOP = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
WINDOWS = os.name == "nt"
VERSION = 1             # of update.json. Only this program knows its shape
# The steps, as update.json has them. In "back" the version that was going in is still whole in the checkout; in the back-
# ones after it, the record, the choices and the modules are already the ones of before.
FORWARD, BACK = ("switch", "install", "clean", "check"), ("back", "back-switch", "back-install", "back-clean")


def cache(*names):
    """The folder of the lock and of the whole copy of the program that began an update. Anybody may empty it."""
    return os.path.join(os.path.expanduser("~"), ".cache", "my-herdr", "update", *names)


def path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "my-herdr", "update.json")


def digest_of(folder):
    """One digest for a whole folder: the names and what they have. None if there is none, or it cannot be read."""
    total = hashlib.sha256()
    try:
        names = sorted(os.path.relpath(os.path.join(d, n), folder) for d, _, files in os.walk(folder) for n in files if not n.endswith(".pyc"))
        for name in names:
            with open(os.path.join(folder, name), "rb") as f:
                total.update(json.dumps([name.replace(os.sep, "/"), hashlib.sha256(f.read()).hexdigest()]).encode())
    except OSError:
        return None
    return total.hexdigest() if names else None


def the_one_that_began():
    """After a cut the checkout may be a mix of two versions: the copy of the program that began that update goes on with it.
    None: there is no such update, or that copy is not whole any more, or this is it."""
    try:
        with open(path(), encoding="utf-8") as f:
            journey = json.load(f)
        if journey["state"] not in FORWARD + BACK or TOP == os.path.realpath(cache("program")) or journey["program"] != digest_of(cache("program")):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return cache("program", "scripts", "update.py")


if __name__ == "__main__":      # before the imports: they may be of two versions
    _other = the_one_that_began()
    if _other:
        signal.signal(signal.SIGINT, signal.SIG_IGN if WINDOWS else lambda *_: None)     # the other one knows what to do with it
        sys.exit(subprocess.call([sys.executable, "-I", _other, *sys.argv[1:]]))

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I does not add it
import claude_account  # noqa: E402
import installed  # noqa: E402
import modules  # noqa: E402
import preferences  # noqa: E402


class Stop(Exception):
    """Why it does not go on, and what to do."""


class Unmoved(Stop):
    """It stopped before the checkout moved: there is nothing to go back from."""


# ---------- Other programs ----------

_pressed = []       # Ctrl+C while a step was running


@contextlib.contextmanager
def whole_steps():
    """Ctrl+C does not stop this program in the middle of a step: pressed() stops the update between two, and it goes back.
    git does not get the key and ends what it does. The installer gets it on the way there, as it is in the same process group: it
    undoes what it did and ends with an error, which is a failure of its step. On the way back it does not, and it ends. On
    Windows it never does: PowerShell would end at once, and as if all had gone well."""
    del _pressed[:]
    before = signal.signal(signal.SIGINT, lambda *_: _pressed.append(1))
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


# A program that Ctrl+C does not reach. On Windows it still has the console, and can ask.
APART = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}


def apart(back):
    """For the installer: on the way back it asks nothing, and Ctrl+C is not for it."""
    return APART if back or WINDOWS else {}


def end(p):
    """A program that is APART, and what it started: on Windows they are not a group that can be ended. It may have ended by itself."""
    if WINDOWS:
        subprocess.run([system32("taskkill.exe"), "/T", "/F", "/PID", str(p.pid)], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        p.kill()        # nothing, if it has ended
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)


def system32(*names):
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", *names)


def pressed():
    if _pressed:
        del _pressed[:]
        raise Stop("you stopped it")


def run(argv, env=None, cwd=None, timeout=600):
    """(exit code, all it wrote). It cannot ask: its input is closed and, but on Windows, it has no terminal."""
    with tempfile.TemporaryFile() as out:       # not a pipe: something that it left running would keep it open
        p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, **APART)
        try:
            p.wait(timeout)
        except BaseException as e:      # Ctrl+C does not reach it
            end(p)
            p.wait()
            raise Stop(f"it did not end in {timeout} s: {' '.join(argv)}") if isinstance(e, subprocess.TimeoutExpired) else e
        out.seek(0)
        return p.returncode, out.read().decode("utf-8", "replace")


def git_env():
    """git never asks: not for a password nor, on Windows, whether to try again with a file that is open."""
    env = {k: v for k, v in os.environ.items() if k not in preferences.GIT_PLACE}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="", SSH_ASKPASS_REQUIRE="never", GCM_INTERACTIVE="never", GIT_ASK_YESNO="false", GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    return env


class GitFailed(Stop):
    pass


def git(*args, data=b"", top=None, timeout=600):
    """What git writes. No hook of the person's runs: they are not for this."""
    options = ("core.fsmonitor=false", "core.hooksPath=" + os.devnull, "core.quotePath=false", "advice.detachedHead=false", "gc.auto=0",
               "maintenance.auto=false", "submodule.recurse=false", "fetch.prune=false", "fetch.pruneTags=false")
    try:
        p = subprocess.Popen(["git", "-C", top or TOP, *(x for o in options for x in ("-c", o)), *args], env=git_env(), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, **APART)
    except OSError as e:
        raise GitFailed(f"git {args[0]}: {e}")
    try:
        out, said = p.communicate(data, timeout=timeout)
    except BaseException as e:      # what it started too: it has its pipes open
        end(p)
        with contextlib.suppress(subprocess.TimeoutExpired):        # something that left its group, or whose parent ended, may still have them
            p.communicate(timeout=5)
        raise GitFailed(f"git {args[0]}: {e}") if isinstance(e, subprocess.TimeoutExpired) else e
    if p.returncode:
        raise GitFailed(f"git {args[0]}: {no_password(said.decode('utf-8', 'replace').strip()) or p.returncode}")
    return out.decode("utf-8", "surrogateescape")


def does(*args):
    """Whether git says yes."""
    try:
        git(*args)
        return True
    except GitFailed:
        return False


def no_password(text):
    return re.sub(r"(\w://)[^/@\s]*@", r"\1", text)


def installer(top):
    """The command that installs what a checkout has."""
    if WINDOWS:
        return [system32("WindowsPowerShell", "v1.0", "powershell.exe"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(top, *INSTALLER.split("/"))]
    return ["sh", os.path.join(top, *INSTALLER.split("/"))]


INSTALLER = "scripts/link.ps1" if WINDOWS else "scripts/link.sh"


def quoted(name):
    """For who types it: in PowerShell, on Windows."""
    return "'" + name.replace("'", "''") + "'" if WINDOWS else shlex.quote(name)


def typed_reload():
    """PowerShell does not run a .sh, and may not have sh in its PATH."""
    script = quoted(os.path.join(TOP, "scripts", "reload.sh"))
    if not WINDOWS:
        return script
    try:
        return f"& {quoted(shell())} {script}"
    except Stop:
        return "sh " + script


def typed_installer():
    return ("powershell -ExecutionPolicy Bypass -File " if WINDOWS else "sh ") + quoted(os.path.join(TOP, *INSTALLER.split("/")))


def for_that_profile(command):
    """Only that command: in PowerShell the variable would stay in the window, and the installer would put my-herdr in that profile."""
    folder = "<the folder of that profile>"
    return (f"$was = $env:CLAUDE_CONFIG_DIR; $env:CLAUDE_CONFIG_DIR = '{folder}'; {command}; $env:CLAUDE_CONFIG_DIR = $was" if WINDOWS else
            f"CLAUDE_CONFIG_DIR={folder} {command}")


def shell():
    """The sh for our own scripts. On native Windows, Git's: it may not be in the PATH, and one of System32 would be WSL's."""
    if not WINDOWS:
        return "sh"
    top = os.path.normpath(git("--exec-path", top=os.path.expanduser("~")).strip())      # ...\Git\mingw64\libexec\git-core
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(top))), "bin", "sh.exe")


# ---------- Versions ----------

NAME = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-[0-9A-Za-z.-]+)?")


def key(version):
    """To compare two: a suffix comes before the version without it, and rc2 before rc10."""
    a, b, c, suffix = NAME.fullmatch(version).groups()
    parts = [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|\D+", suffix or "")]
    return int(a), int(b), int(c), not suffix, parts


def origin_tags(timeout=600):
    there = {}
    for line in git("ls-remote", "--tags", "origin", timeout=timeout).splitlines():
        sha, _, ref = line.partition("\t")
        name = ref[len("refs/tags/"):]
        if NAME.fullmatch(name.removesuffix("^{}")) and (name.endswith("^{}") or name not in there):       # ^{}: the commit of one with a message
            there[name.removesuffix("^{}")] = sha
    return there


def bring_tags():
    """{version: commit} of origin, once its new tags are here. One that we had and is another commit now stops it."""
    if not does("remote", "get-url", "origin"):
        raise Stop("this checkout has no origin, which is where the versions come from")
    there, here = origin_tags(), local_tags()
    moved = sorted(v for v in there if v in here and here[v] != there[v])
    if moved:
        raise Stop(f"{', '.join(moved)}: that tag is another commit in origin now. A version that is out never moves: find out why before "
                   "anything else (somebody may have changed what it has)")
    new = [v for v in there if v not in here]
    if new:
        git("fetch", "-q", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", "origin", *(f"refs/tags/{v}:refs/tags/{v}" for v in new))
        here = local_tags()
        if any(here.get(v) != there[v] for v in new):
            raise Stop("origin changed its tags just now: run my-update again")
    return there


def local_tags():
    out = {}
    for line in git("for-each-ref", "refs/tags/v*", "--format=%(refname:strip=2) %(objectname) %(*objectname)").splitlines():
        name, sha, *inside = line.split(" ")
        if NAME.fullmatch(name):
            out[name] = inside[0] if inside and inside[0] else sha
    return out


def agree(journey):
    """Whether origin has each of the two versions of update.json, (from, to), as it says: somebody may have edited it, and the
    installer of the one that is put in place is going to run. The one that is left behind only has to be here: it may have been
    withdrawn, which is a reason to leave it. If origin does not answer, with the tags of here: to go back no network is needed."""
    here = versions = local_tags()
    try:
        there = origin_tags(timeout=30)
        versions = {v: c for v, c in here.items() if there.get(v) == c}
    except GitFailed:
        print("origin does not answer: the two versions of that update, " + " and ".join(map(with_commit, (journey["from"], journey["to"])))
              + ", were looked for only in the tags of this checkout")
    out = []
    for where in (journey["from"], journey["to"]):
        name, commit = where["version"], where["commit"]
        if not does("cat-file", "-e", commit + "^{commit}"):
            raise Stop(f"{path()} says {called(where)}, and this checkout does not have that commit ({commit[:9]})")
        out.append((not name or versions.get(name) == commit) and not own_commits(commit, versions))
        if out[-1]:
            where["version"] = name or max((v for v, c in versions.items() if c == commit), key=key, default="")
    return out


def with_commit(where):
    return f"{where['version'] or where['branch'] or 'the commit'} ({where['commit'][:9]})"


def not_in_origin(where, which):
    return (f"{with_commit(where)}, the one {which}, is not in origin" + " with that name" * bool(where["version"])
            + ": it was withdrawn or moved, or somebody edited update.json")


def left_behind(where):
    print(not_in_origin(where, "that is left behind"))


def not_put(where):
    return Stop(f"{not_in_origin(where, 'to put in place')}. Its installer is not run. {path()} says how to go back by hand (by_hand): whoever does it "
                "trusts that commit")


def place(versions):
    """Where the checkout is: {commit, branch, version}, "" for the ones it is not in."""
    commit = git("rev-parse", "HEAD").strip()
    return {"commit": commit, "branch": git("branch", "--show-current").strip(),
            "version": max((v for v, c in versions.items() if c == commit), key=key, default="")}


def called(where):
    return where["version"] or f"{where['branch'] or 'the commit'} ({where['commit'][:9]})"


def notes(commit, after, until):
    """What CHANGELOG.md of a commit says of the versions after one and until another: the newest first, as it has them."""
    try:
        text = git("show", f"{commit}:CHANGELOG.md")
    except GitFailed:
        return "(this version has no CHANGELOG.md)"
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs"))       # nothing that drives the terminal
    out, on = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            name = re.match(r"## \[?v?(\d+\.\d+\.\d+[^\s\]]*)", line)
            name = NAME.fullmatch("v" + name[1]) if name else None
            on = bool(name) and (not after or key(after) < key(name[0])) and key(name[0]) <= key(until)
        if on:
            out.append(line)
    return "\n".join(out).strip() or "(CHANGELOG.md says nothing of it)"


# ---------- The files of the checkout ----------

def tree(commit):
    """{path: (mode, the hash of what it has)} of a commit."""
    out = {}
    for entry in git("ls-tree", "-r", "-z", commit).split("\0"):
        if entry:
            what, _, name = entry.partition("\t")
            mode, _, sha = what.split(" ")
            if mode != "160000":
                out[name] = mode, sha
    return out


def at(name):
    return os.path.join(TOP, *name.split("/"))


def same(name):
    return os.path.normcase(name)


def tracked():
    return {same(n) for n in git("ls-files", "-z").split("\0") if n}


def hashes(names):
    """{path: the hash git gives to what is there now}, with its filters (line ends): of the ones that are a file or a link. As for
    git, what is beyond a link to a folder is not there: it is of somewhere else."""
    out, files, folders = {}, [], {}
    for name in names:
        folder = name.rpartition("/")[0]
        if folder not in folders:
            folders[folder] = any(os.path.islink(at(folder[:m.start()])) for m in re.finditer("/|$", folder)) if folder else False
        if folders[folder]:
            continue
        if os.path.islink(at(name)):
            out[name] = git("hash-object", "--stdin", data=os.fsencode(os.readlink(at(name)))).strip()
        elif os.path.isfile(at(name)):
            files.append(name)
    let_go(files)
    plain = [n for n in files if "\n" not in n and not n.startswith('"')]
    if plain:
        got = git("hash-object", "--stdin-paths", data="".join(n + "\n" for n in plain).encode("utf-8", "surrogateescape")).split()
        out.update(zip(plain, got))
    out.update({n: git("hash-object", "--", n).strip() for n in files if n not in out})
    return out


def let_go(names):
    """On Windows a program may have a file open and let nobody read it: git would say that it changed. Waits for it, and stops if it
    stays so. Whether it had to wait."""
    for n, wait in enumerate(WAITS if WINDOWS else ()):
        closed = [name for name in names if os.path.isfile(at(name)) and not opens(at(name))]
        if not closed:
            return n > 0
        if wait is None:
            raise Stop(f"another program has these files of {TOP} open, and nobody else can read them: {few(closed)}. Close it, and run my-update again")
        time.sleep(wait)
    return False


def opens(name):
    try:
        with open(name, "rb"):
            return True
    except PermissionError:
        return False
    except OSError:
        return True


def edited():
    """The files of the repo with changes that are not in a commit, also the ones that git was told not to look at."""
    out = [p[3:] for p in git("status", "--porcelain=v1", "-z", "--untracked-files=no", "--no-renames").split("\0") if p]
    if let_go(out):
        return edited()
    hidden = [e[2:] for e in git("ls-files", "-v", "-z").split("\0") if e and (e[0].islower() or e[0] == "S")]
    if hidden:
        index = {e.partition("\t")[2]: e.split(" ")[1] for e in git("ls-files", "-s", "-z").split("\0") if e}
        out += [n for n, sha in hashes(hidden).items() if sha != index[n] and n not in out]
    return sorted(out)


def in_the_way(want, known=()):
    """The files that git does not track and are where a version (want) has something: git would write over them, or not go on. Also
    the ones that .gitignore hides. known: the ones whose content was looked at."""
    ours, out, folders = tracked(), set(), set()
    for name in want:
        parts = name.split("/")
        folders.update("/".join(parts[:n]) for n in range(1, len(parts)))
        if same(name) in ours:
            continue
        there = at(name)
        if os.path.isdir(there) and not os.path.islink(there):
            closed = []         # the folders that cannot be read: nobody knows what they have
            inside = [os.path.join(d, n) for d, folders_, files in os.walk(there, onerror=lambda e: closed.append(e.filename))
                      for n in (*files, *(f for f in folders_ if os.path.islink(os.path.join(d, f))))]
            inside = [os.path.relpath(p, TOP).replace(os.sep, "/") for p in (*inside, *closed)]
            out.update(n for n in inside if same(n) not in ours and n not in known)
        elif os.path.lexists(there) and name not in known:
            out.add(name)
    out.update(f for f in folders if os.path.lexists(at(f)) and (os.path.islink(at(f)) or not os.path.isdir(at(f))) and same(f) not in ours and f not in known)
    return sorted(out)


def few(names):
    return ", ".join(names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else "")


def refuse_in_the_way(want, version, left=False):
    """left: the ones that are, byte for byte, as that version has them do not count: the update that left it could not delete them."""
    names = in_the_way(want)
    if left:
        there = hashes(n for n in names if n in want)
        names = [n for n in names if n not in there or there[n] != want[n][1]]
    if names:
        raise Stop(f"{version} has files where you have others that git does not know, and yours would be lost: {few(names)}. Move them out of "
                   f"{TOP} and run my-update again")


WAITS = (0.5, 1, None)      # between tries: an antivirus lets a file go in a moment


def move(where, between, first=False):
    """Puts the checkout in one of the two versions of an update (between: their commits). first: nothing was moved yet, so it has to
    be clean. If not, git may have been cut half way: what is there is written over only if each file is as one of the two versions
    has it."""
    want, other = tree(where["commit"]), tree(next(c for c in between if c != where["commit"]))
    touched = {n: {t[n][1] for t in (want, other) if n in t} for n in {*want, *other} if want.get(n) != other.get(n)}
    one = {}        # on Windows, a name that changes only in its capitals is one file, as either of the two has it
    for n, shas in touched.items():
        one.setdefault(same(n), set()).update(shas)
    touched = {n: one[same(n)] for n in touched}
    head = "refs/heads/" + where["branch"]
    branch = bool(where["branch"]) and does("show-ref", "--verify", "-q", head) and git("rev-parse", head).strip() == where["commit"]
    for wait in WAITS:
        how = []
        try:
            now = edited()
            if first:
                if now:
                    raise Stop(f"these files changed meanwhile: {few(now)}")
                refuse_in_the_way(want, called(where))
        except Stop as e:
            raise Unmoved(e) if first else e
        if not first:
            before = {n: stamp(n) for n in touched}
            there, ours = hashes(touched), tracked()
            if git("rev-parse", "HEAD").strip() == where["commit"] and not {*now} & {*touched} \
                    and all(there.get(n) == want[n][1] if n in want else there.get(n) in (None, *touched[n]) for n in touched):
                return moved(where, want, touched)      # it is there already, and an edit in any other file is not of this
            strange = [n for n, sha in there.items() if sha not in touched[n]] + [n for n in now if n not in touched and os.path.lexists(at(n))] \
                + in_the_way(want, touched)
            if strange:
                raise Stop(f"these files are neither as {called(where)} has them nor as the other version does, and they may be yours: "
                           f"{few(sorted({*strange}))}. Keep a copy of what is yours, put them back (git restore <file>), and run my-update again")
            how = ["--discard-changes"] if now else []
        if branch and wait is None:
            branch = False
            print(f"{where['branch']} cannot be put in place, maybe because another worktree has it: the checkout goes to its commit without the "
                  f"branch. When it is free: git switch {where['branch']}")
        try:
            # The ones git wrote just before it was cut, which it does not know and would not write over: as a version has them.
            for name in () if first else [n for n in there if same(n) not in ours]:
                if stamp(name) != before[name]:     # somebody wrote in it since it was read: it is looked at again
                    raise Stop(f"{name} changed meanwhile")
                delete(name)
            first = False
            git("switch", "-q", "--no-overwrite-ignore", *how, *([where["branch"]] if branch else ["--detach", where["commit"]]))
            if git("rev-parse", "HEAD").strip() == where["commit"] and not edited():
                return moved(where, want, touched)
            why = "git ended, but the checkout is not as that version has it"
        except (Stop, OSError) as e:
            why = e
        if wait is None:
            raise Stop(f"the checkout could not be put in {called(where)}: {why}")
        time.sleep(wait)


def delete(name):
    os.unlink(at(name))
    with contextlib.suppress(OSError):
        os.removedirs(os.path.dirname(at(name)))


def stamp(name):
    try:
        s = os.lstat(at(name))
    except OSError:
        return None
    return s.st_ino, s.st_size, s.st_mtime_ns


def moved(where, want, touched):
    """Once git has ended. On Windows it says that all went well and leaves there a file of the other version that a program has open."""
    forget_compiled(touched)
    for wait in WAITS:
        here = [n for n in touched if n not in want and os.path.lexists(at(n))]
        ours, left, theirs = tracked() if here else (), [], []
        before = {n: stamp(n) for n in here}
        for name, sha in hashes(n for n in here if same(n) not in ours).items():
            if sha in touched[name] and stamp(name) == before[name]:      # to read them takes a while, and somebody may write meanwhile
                try:
                    delete(name)
                except OSError:
                    left.append(at(name))
            else:
                theirs.append(at(name))
        if theirs and (not left or wait is None):
            print(f"WARNING: {called(where)} does not have these files, and they changed meanwhile, so they stay: {few(theirs)}")
        if not left:
            return
        if wait is None:
            print(f"WARNING: {called(where)} does not have these files, and another program has them open: {few(left)}. Close it, and delete them")
        else:
            time.sleep(wait)


def forget_compiled(names):
    """Python tells whether a compiled file is of a source by the second and the size, and there and back may be in one second."""
    for folder, _, file in (at(n).rpartition(os.sep) for n in names if n.endswith(".py")):
        for compiled in glob.glob(os.path.join(glob.escape(folder), "__pycache__", glob.escape(file[:-3]) + ".*.pyc")):
            with contextlib.suppress(OSError):
                os.unlink(compiled)


def unlock():
    """A git that was killed leaves its locks, and no other git goes on. Only after a cut of ours, and only if they stay."""
    folder = git("rev-parse", "--absolute-git-dir").strip()
    for wait in (*[0.2] * 15, None):
        left = [p for p in (os.path.join(folder, n) for n in ("index.lock", "HEAD.lock")) if os.path.lexists(p)]
        if not left:
            return
        if wait:
            time.sleep(wait)
    for p in left:
        print(f"taking away {p}, which the git that was cut short left")
        os.unlink(p)


# ---------- What another program has open ----------

def open_now(one, two):
    """On Windows, what would not let the checkout go from one of these versions to the other: the files that change and git could not
    take away (the script that a shell is running does not count: it lets it), and the installed ones that the installer has to
    replace or take out. A layout is a hard link, which git breaks: with it open, the installer could not make it again, there
    nor back."""
    if not WINDOWS:
        return []
    a, b = tree(one["commit"]), tree(two["commit"])
    changed = {n for n in {*a, *b} if a.get(n) != b.get(n)}
    out = [at(n) for n in sorted(changed) if os.path.isfile(at(n)) and not goes(at(n))]
    commands = listed(one["commit"], "command") ^ listed(two["commit"], "command")
    for u in installed.load()[1]["units"]:
        if u["checkout"] != TOP.replace("\\", "/") or u["origin"] != "ours":
            continue
        if u["kind"] == "hardlink":
            mine = os.path.relpath(u["target"], TOP).replace(os.sep, "/") in changed
        elif u["kind"] == "file":       # a launcher, or the copy of a theme
            base = os.path.basename(u["file"])
            mine = re.sub(r"\.cmd$", "", base) in commands or "herdr/themes/" + base in changed
        else:
            continue
        name = u["path"] if u["kind"] == "hardlink" else u["file"]
        if mine and installed.held(name) == installed.HELD:
            out.append(name)
    return out


def goes(name):
    """Whether it could be deleted now: whoever has it open lets that be done."""
    def one():
        with installed.claude_memory.opened(name, 0x00010000, 7):       # DELETE, shared with everybody
            pass
    try:
        installed.patiently(one)
        return True
    except OSError as e:
        return e.winerror != 32         # ERROR_SHARING_VIOLATION


def nothing_open(one, two):
    names = open_now(one, two)
    if names:
        raise Stop(f"another program has open what changes between {called(one)} and {called(two)}: {few(names)}. Close it, and run my-update again. "
                   "Nothing was moved")


# ---------- The journey ----------

# What an update may change and does not come from the checkout. Not the settings of Claude Code: they may have secrets, and the
# installer knows how to give them back.
KEPT = {"preferences": preferences.default_path, "modules": modules.installed_path, "record": installed.path}


def sound(got):
    return got["v"] == VERSION and isinstance(got["checkout"], str) and got["state"] in (*FORWARD, *BACK, "done") \
        and all(isinstance(got[w][k], str) for w in ("from", "to") for k in ("commit", "branch", "version")) \
        and all(re.fullmatch("[0-9a-f]{40,64}", got[w]["commit"]) for w in ("from", "to")) \
        and all(isinstance(got["before"][n], (str, type(None))) for n in KEPT) \
        and isinstance(got.get("after", {}), dict) and (got["state"] != "done" or "after" in got) and isinstance(got["up"], bool)


def load():
    """(state, journey) of update.json. state: none, broken, newer (a later version wrote it), done or half. The update of before,
    inside it, is left out if it is broken: only going back twice needs it."""
    try:
        with open(path(), encoding="utf-8") as f:
            got = json.load(f)
        if type(got["v"]) is int and got["v"] > VERSION:
            return "newer", None
        if sound(got):
            older = got
            while "previous" in older:
                try:
                    fine = sound(older["previous"]) and older["previous"]["state"] == "done"
                except (KeyError, TypeError):
                    fine = False
                if not fine:
                    del older["previous"]
                    break
                older = older["previous"]
            return "done" if got["state"] == "done" else "half", got
    except FileNotFoundError:
        return "none", None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "broken", None


def raw(text):
    return None if text is None else text.encode("utf-8", "surrogateescape")


def digest(text):
    return None if text is None else installed.digest(raw(text))


def texts():
    return {n: None if data is None else data.decode("utf-8", "surrogateescape") for n, data in ((n, installed.read(p())) for n, p in KEPT.items())}


def digests():
    return {n: digest(t) for n, t in texts().items()}


def save(journey, state):
    """Its letters as they are: a person may have to copy by_hand from it."""
    journey["state"] = state
    try:
        data = json.dumps(journey, indent=1, ensure_ascii=False).encode()
    except UnicodeEncodeError:      # a name or a text that is not UTF-8
        data = json.dumps(journey, indent=1).encode()
    modules.replace(path(), data + b"\n", mode=0o600)


def begin(here, target, up, previous):
    """The journey, not written yet. up: the version that goes in is the later one. by_hand: for who has lost this program; its
    copy may still be there. --make-way takes out what the installer does not know: a hook without its script blocks every call."""
    commit, python = here["commit"], f"& {quoted(sys.executable)} -I" if WINDOWS else "python3 -I"
    by_hand = ["An update of my-herdr was cut short. If my-update is not found or does not run, its copy may still be there:",
               f"{python} {quoted(cache('program', 'scripts', 'update.py'))}",
               f"If that does not run either, keep a copy of any file of yours in {TOP}, and run these three, in this order, to go back:",
               f"git -C {quoted(TOP)} switch --discard-changes --detach {commit}",
               typed_installer(),
               f"{python} {quoted(os.path.join(TOP, 'scripts', 'install.py'))} --make-way {commit}",
               "The guards of that version are in place when they end. Your choices as they were are in this file: before, preferences. "
               "Once you have them, delete it."]
    if WINDOWS:     # JSON would write each \\ twice, and PowerShell takes the other
        by_hand = [line.replace("\\", "/") for line in by_hand]
    return {"v": VERSION, "checkout": TOP, "state": "", "from": here, "to": target, "up": up,
            "by_hand": by_hand,
            "program": keep_program(), "before": texts(), **({"previous": previous} if previous else {})}


def private(folder):
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)


def tail(text):
    return "\n".join(text.strip().splitlines()[-15:])


def keep_program():
    """The whole copy of this program that goes on after a cut, tried; gives its digest."""
    private(cache())
    shutil.rmtree(cache("program"), ignore_errors=True)
    names = [os.path.relpath(p, TOP) for p in glob.glob(os.path.join(glob.escape(TOP), "scripts", "*.py"))]
    for name in (*names, os.path.join("scripts", "modules.tsv"), os.path.join("claude", "settings.my-herdr.json")):
        os.makedirs(os.path.dirname(cache("program", name)), exist_ok=True)
        shutil.copyfile(os.path.join(TOP, name), cache("program", name))
        if installed.read(cache("program", name)) != installed.read(os.path.join(TOP, name)):
            raise Stop(f"{cache('program', name)} could not be written whole")
    code, out = run([sys.executable, "-I", cache("program", "scripts", "update.py"), "--help"])
    if code:
        raise Stop(f"the copy of this program does not run: {tail(out)}")
    return digest_of(cache("program"))


@contextlib.contextmanager
def alone():
    """Nobody else updates or installs meanwhile. Gives what lets our own installer in."""
    private(cache())
    with installed.lock("update/lock", "another my-update is running: wait until it ends"), contextlib.ExitStack() as held:
        held.enter_context(installed.lock())

        @contextlib.contextmanager
        def let_in():
            held.close()
            try:
                yield
            finally:
                for wait in (*[0.2] * 50, None):        # somebody else's may have come first
                    try:
                        held.enter_context(installed.lock())
                        break
                    except ValueError:
                        if wait is None:
                            raise
                        time.sleep(wait)
        yield let_in


def running():
    """Whether a my-update is at work now. Nothing is written to know it."""
    if not os.path.exists(cache("lock")):
        return False
    try:
        with installed.lock("update/lock"):
            return False
    except (OSError, ValueError):
        return True


def notice():
    """What an installer says if an update was cut short, or None. Not to the installers that an update runs."""
    state, journey = load()
    if state != "half" or running():
        return None
    return (f"an update of my-herdr from {called(journey['from'])} to {called(journey['to'])} was left half done in {journey['checkout']}: run "
            f"my-update, which goes back or ends it ({path()} says how without it)")


# ---------- The steps ----------

def make_way(journey, commit, program):
    """What only the other version has goes, and the version at commit stays (scripts/install.py). Before the checkout moves, all but
    its guards; once the installer of that version has put its own, the guards too: no profile is without guards at any moment."""
    if subprocess.call([sys.executable, "-I", os.path.join(program, "scripts", "install.py"), "--make-way", commit], **apart(journey["state"] in BACK)):
        raise Stop("what only one of the two versions has could not be taken out")


def second_pass(top, env=None):
    """The installer has nothing left to do, and the guards work with the command they have (it tries them)."""
    # On Windows, by link.ps1: it looks for the Python and the Git Bash that the commands have, which may not be the ones of here.
    argv = installer(top) if WINDOWS else [sys.executable, "-I", os.path.join(top, "scripts", "install.py")]
    code, out = run([*argv, "--dry-run"], env=env)
    if code:
        raise Stop(f"the installer says, once it has ended: {tail(out)}")
    if "my-herdr changes:" in out:
        raise Stop("the installer has something left to do once it has ended: " + tail(out[out.index("my-herdr changes:"):]))


def profiles():
    """The Claude Code profiles that the installers write in, the ones that are there."""
    second = claude_account.second_profile()
    found = [os.environ.get("CLAUDE_CONFIG_DIR") or claude_account.WORK, *([claude_account.WORK, second] if second else [])]
    return [f for f in {os.path.realpath(f): f for f in found}.values() if os.path.isdir(f)]


def seen_files():
    return [os.path.join(f, "settings.json") for f in profiles()]


def called_by(file):
    """{the script of this checkout that some settings run now, by its name in the repo}."""
    top = TOP.replace("\\", "/") + "/"
    scripts = (modules.script_of(hook.get("command")) for _, _, hook in modules.hooks_of(modules.read_settings_file(file)))
    return {s[1][len(top):] for s in scripts if s and s[1].startswith(top)}


def not_seen():
    """The settings of a profile that the record knows, still run our hooks, and the installer does not see from this terminal. The
    file, as the record has it: settings.json may be a link to one of another name, and its folder is not a profile then."""
    files = {u["file"] for u in installed.load()[1]["units"] if u["kind"] == "hook" and u["origin"] == "ours" and u["checkout"] == TOP.replace("\\", "/")}
    lost = {os.path.realpath(f) for f in files} - {os.path.realpath(f) for f in seen_files()}
    return [f for f in sorted(lost) if called_by(f)]


def called_scripts():
    return {s for file in (*seen_files(), *not_seen()) for s in called_by(file)}


def refuse_lost():
    """Its settings would come back with the hooks of the other version, and one without its script stops every call."""
    installed.refuse_lost(installed.load()[1], then="run my-update again")


def every_profile():
    lost = not_seen()
    if not lost:
        return
    why = (f"my-herdr is installed in {', '.join(lost)}, the settings of a Claude Code profile that the installer does not see from this terminal: its "
           "guards would stop every call there. ")
    if len(lost) == 1 and not any(called_by(f) for f in seen_files()):
        raise Stop(why + "It is the only one with my-herdr, so this is enough: " + for_that_profile("my-update"))
    work = os.path.realpath(os.path.join(claude_account.WORK, "settings.json")) in map(os.path.realpath, lost)       # the installer sees it if there is a second
    raise Stop(why + f"If you use it, write {os.environ.get('CLAUDE_CONFIG_DIR') if work else 'the folder of that profile'} in "
               f"{os.path.join(preferences.config_dir(), 'second-profile')}, and run my-update again. If you do not want my-herdr there any more: "
               f"{for_that_profile('my-unlink --force')}, and then {typed_installer()}")


def switched_off(file):
    return modules.read_settings_file(file).get("disableAllHooks") is True


def guarded(file):
    """As claude_account.py guarded <folder>, which is what looks at the ones of this terminal: the guards work, or the person
    turned them off and there is none."""
    return claude_account.guarded_file(file) or preferences.load().get("module.guards") == "off" \
        and not modules.scripts_in(modules.read_settings_file(file)) & modules.hook_names(modules.load(), "guards")


def verify():
    """Step 7, for whichever version is in place."""
    second_pass(TOP)
    gone = [s for s in sorted(called_scripts()) if not os.path.isfile(at(s))]
    if gone:
        raise Stop(f"the settings of Claude Code still run what this version does not have: {', '.join(gone)}")
    bad = [os.path.join(folder, "settings.json") for folder in profiles()
           if run([sys.executable, "-I", os.path.join(TOP, "scripts", "claude_account.py"), "guarded", folder])[0]]
    for file in (*bad, *(f for f in not_seen() if not guarded(f))):
        raise Stop(f"{file} is without the guards" + ', because it has "disableAllHooks": true' * switched_off(file))


def install(let_in, ask):
    """The installer of the version in place. ask: the person may be asked, as always; if not, what is theirs is left alone."""
    with let_in():
        code = subprocess.call(installer(TOP), **({} if ask else {"stdin": subprocess.DEVNULL}), **apart(not ask))
    if code:
        raise Stop(f"the installer did not end well (exit {code})")


def forward(journey, let_in, start="switch", first=False):
    """Steps 5 to 7. start: the one to go on from."""
    both = [journey[w]["commit"] for w in ("from", "to")]
    if start == "switch":
        save(journey, "switch")
        pressed()
        move(journey["to"], both, first)
    save(journey, "install")
    pressed()
    untouched = digests()["preferences"] in (digest(journey["before"]["preferences"]), journey.pop("left", None))
    try:
        install(let_in, ask=True)
    finally:
        if untouched:       # what they are now is the installer's work, and going back may undo it
            journey["left"] = digests()["preferences"]
    save(journey, "clean")
    pressed()
    with let_in():      # the later of the two versions knows more
        make_way(journey, journey["to"]["commit"], TOP if journey["up"] or digest_of(cache("program")) != journey["program"] else cache("program"))
    save(journey, "check")
    pressed()
    if git("rev-parse", "HEAD").strip() != journey["to"]["commit"]:
        raise Stop(f"the checkout is not in {called(journey['to'])}: somebody moved it meanwhile")
    verify()
    journey["after"] = digests()
    journey.get("previous", {}).pop("previous", None)       # one is enough, and the file would grow with each update
    save(journey, "done")
    shutil.rmtree(cache("program"), ignore_errors=True)


def back(journey, let_in, out=False):
    """To the version of before, from any step. out: my-unlink took the installation out meanwhile: only the checkout and the
    choices are put back."""
    both, state = [journey[w]["commit"] for w in ("from", "to")], journey["state"]
    if state in ("install", "clean", "check", "done", "back"):
        save(journey, "back")
        there = git("rev-parse", "HEAD").strip() == journey["from"]["commit"]       # the person moved it: --make-way does it all at the end
        if not out and not there and texts()["record"] != journey["before"]["record"]:
            with let_in():      # before the checkout moves: the version that is in place knows best what it put
                try:
                    make_way(journey, journey["from"]["commit"], TOP)
                except Stop:
                    if digest_of(cache("program")) != journey["program"]:
                        raise
                    make_way(journey, journey["from"]["commit"], cache("program"))
    if state in (*FORWARD, "done", "back"):
        give_back(journey, out)
        save(journey, "back-switch")
    move(journey["from"], both)
    if not out:
        save(journey, "back-install")
        install(let_in, ask=False)
        save(journey, "back-clean")
        with let_in():
            make_way(journey, journey["from"]["commit"], TOP)


def give_back(journey, out):
    """The choices and the modules of before. What changed the choices may be the new version, or the person: if it cannot be told,
    what there is now is kept beside."""
    now, before = texts(), journey["before"]
    place = KEPT["preferences"]()
    if now["preferences"] not in (None, before["preferences"]) and digest(now["preferences"]) != journey.get("left"):
        beside = installed.free(place + ".before-my-herdr")
        shutil.copy2(place, beside)
        print(f"your choices are not the ones of when the update began: as they are now, they are kept in {beside}")
    for name in ("preferences",) if out else ("preferences", "modules"):
        if now[name] != before[name]:
            modules.replace(KEPT[name](), raw(before[name]), mode=0o600)


def end_back(journey):
    """There is no update any more: the one before it, if there was one, can be undone again."""
    previous = journey.get("previous")
    if previous:
        if previous["after"] == {n: digest(t) for n, t in journey["before"].items()}:
            previous["after"] = digests()       # the installer dates its copies again
        save(previous, "done")
    else:
        os.unlink(path())
    shutil.rmtree(cache("program"), ignore_errors=True)


def go_back(journey, let_in, out=False):
    """back(), and what the person is told if it cannot; whether it went back."""
    try:
        back(journey, let_in, out)
        end_back(journey)
    except (Stop, OSError, ValueError) as e:
        names = []
        with contextlib.suppress(Stop, OSError, ValueError):
            names = open_now(journey["from"], journey["to"])
        print(f"ERROR: {e}\nmy-update: it could not go back to {called(journey['from'])}, and it is half done. "
              + f"Now another program has open {few(names)}: close it. " * bool(names)
              + f"Once that is solved, run my-update again. {path()} says how to do it by hand", file=sys.stderr)
        return False
    if not out:
        try:
            verify()
        except (Stop, OSError, ValueError) as e:
            print(f"WARNING: {e}", file=sys.stderr)
    return True


def carry(journey, let_in, start, first=False, way_back=True):
    """Goes forward and, if it fails, back. way_back: whether the one of before can be put in place (agree)."""
    try:
        forward(journey, let_in, start, first)
    except Unmoved:
        end_back(journey)
        raise
    except (Stop, OSError, ValueError) as e:
        if not way_back:
            raise Stop(f"{e}. It is half done, and it does not go back: {not_put(journey['from'])}")
        print(f"ERROR: {e}\nmy-update: going back to {called(journey['from'])}", file=sys.stderr)
        if go_back(journey, let_in):
            print(f"my-update: it is in {called(journey['from'])} again, as it was", file=sys.stderr)
            reload_window()
        return 1
    print(f"my-herdr is in {called(journey['to'])}. To go back to {called(journey['from'])}: my-update --back")
    reload_window()
    return 0


def reload_window():
    """The open window does not read the mods again by itself."""
    try:
        code, out = run([shell(), os.path.join(TOP, "scripts", "reload.sh")], timeout=60)
    except (Stop, OSError) as e:
        code, out = 1, str(e)
    if code == 0:
        print("the open window of herdr was reloaded")
    elif re.search("(?m)^Reloaded: ", out):
        print(f"the open window of herdr was reloaded, and it says errors: to see them, run {typed_reload()}")
    elif "No herdr window is open" not in out:
        print(f"the open window of herdr could not be reloaded: run {typed_reload()}")


# ---------- Whether it can be done ----------

def a_person():
    if not modules.at_terminal():
        raise Stop("my-update changes the guards of every session, so a person has to run it, at a terminal (not an agent, nor a pipe)"
                   + (". A Git Bash window may not count as one: use PowerShell" if WINDOWS else ""))


def a_checkout():
    """Its git folder."""
    if not does("rev-parse", "--git-dir") or os.path.realpath(git("rev-parse", "--show-toplevel").strip()) != os.path.realpath(TOP):
        raise Stop(f"{TOP} is not a git checkout, and the versions come with git: clone the repo and install from there")
    own, common = (os.path.realpath(os.path.join(TOP, git("rev-parse", x).strip())) for x in ("--git-dir", "--git-common-dir"))
    if own != common:
        raise Stop(f"{TOP} is a git worktree: run my-update from the main checkout")
    return own


def is_the_installed_one():
    state, record, _ = installed.load()
    if state == "missing":
        raise Stop(f"nothing says what is installed ({installed.path()}): run the installer of this checkout first: {typed_installer()}")
    if state == "broken":
        raise Stop(f"{installed.path()} cannot be read: run the installer of this checkout first, which writes another: {typed_installer()}")
    if state == "newer":
        raise Stop(f"{installed.path()} was written by a newer my-herdr than this one")
    owners = {u["checkout"] for u in record["units"] if u["kind"] == "hook" and u["origin"] == "ours"}
    if owners != {TOP.replace("\\", "/")}:
        raise Stop(f"what is installed is of {', '.join(sorted(owners)) or 'nobody'}, and this checkout is {TOP}: run the my-update of that one, or the "
                   "installer of this one first")


def may_change():
    """What has to be so before the checkout moves, in any direction. Nothing is written."""
    folder = a_checkout()
    is_the_installed_one()
    refuse_lost()
    every_profile()
    off = [f for f in seen_files() if switched_off(f)]
    if off:
        raise Stop(f'{", ".join(off)} has "disableAllHooks": true: no guard runs there, and an update ends by looking that they do. '
                   "Take that line out, and run my-update again")
    if any(os.path.exists(os.path.join(folder, n)) for n in ("MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "REVERT_HEAD", "sequencer")):
        raise Stop(f"there is a merge or a rebase half done in {TOP}: end it, or leave it (git status says how)")
    if os.path.exists(os.path.join(folder, "index.lock")):
        raise Stop(f"another git is at work in {TOP}: wait until it ends")
    names = edited()
    if names:
        raise Stop(f"these files of {TOP} have changes that are not in a commit: {few(names)}. Put them back (git restore <file>), or keep them apart and bring them after the update (git stash, and then "
                   "git stash pop). A commit of your own does not do: my-update goes from one version to another")


def own_commits(commit, versions):
    """How many commits there are in one that are neither in origin/main nor in a version."""
    main = ["refs/remotes/origin/main"] if does("show-ref", "--verify", "-q", "refs/remotes/origin/main") else []
    return int(git("rev-list", "--count", commit, "--not", *main, *versions.values()))


def ancestor(a, b):
    return does("merge-base", "--is-ancestor", a, b)


def before_it(commit, versions):
    """The last version that a commit comes from, or ""."""
    return max((v for v, c in versions.items() if ancestor(c, commit)), key=key, default="")


CODE = "Who works on the code goes on with git pull and the installer (scripts/link.sh, or scripts/link.ps1 on native Windows)"


def last_of(versions):
    return max((v for v in versions if "-" not in v), key=key, default=None)


def choose(here, versions, wanted):
    """The version to go to; None if it is already there."""
    if not here["version"] and here["branch"] != "main":
        raise Stop(f"{TOP} is in {called(here)}, which is neither a version nor main. {CODE}; to follow the versions: git switch main (if you have commits here, give them a branch first, or they are lost from sight: git branch mine)")
    if own_commits(here["commit"], versions):
        raise Stop(f"{TOP} has commits that are only here, and a version does not have them. {CODE}")
    if wanted and wanted not in versions:
        raise Stop(f"origin has no version {wanted}; it has {', '.join(sorted(versions, key=key)[-5:]) or 'none'}")
    name = wanted or last_of(versions)
    if not name:
        raise Stop("origin has no version yet")
    if versions[name] == here["commit"]:
        return None
    if not wanted and here["version"] and key(name) < key(here["version"]):
        raise Stop(f"the last version is {name}, and {here['version']} is later. To go to it all the same: my-update --to {name}")
    if not wanted and not here["version"] and not ancestor(here["commit"], versions[name]):
        raise Stop(f"main has changes that {name}, the last version, does not have yet. {CODE}. To go to that version all the same: my-update --to {name}")
    return name


# ---------- What the person reads before the question ----------

def sessions():
    """[a name for each open agent session of this computer], or None if herdr does not say."""
    try:
        r = subprocess.run(["hc", "ls", "--json"], capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
        rows = json.loads(r.stdout.decode("utf-8", "replace"))["terminals"]
        return [f"{t.get('address')} ({t['agent']})" for t in rows if t.get("state") == "live" and t.get("agent") and "/" not in str(t.get("address"))]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError):
        return None


def listed(commit, kind, module=""):
    """The names of a kind that modules.tsv has at a commit. module: only of that one."""
    rows = (line.rstrip("\r").split("\t") for line in git("show", f"{commit}:scripts/modules.tsv").splitlines())
    return {f[2] for f in rows if len(f) == 5 and f[1] == kind and (not module or module in f[0].split("+"))}


def tell(here, target, up):
    versions = local_tags()
    base = here["version"] or before_it(here["commit"], versions)
    low, high, newer = (base, target["version"], target) if up else (target["version"], base, here)
    print(f"my-herdr, in {TOP}: from {called(here)} to {called(target)}\norigin: {no_password(git('remote', 'get-url', 'origin').strip())}\n\n"
          + ("What changes:" if up else "That version is older. What goes away:") + f"\n{notes(newer['commit'], low, high) if high else '(nothing says)'}\n")
    there = sessions()
    print("The guards and hooks of every open Claude Code session change at once: "
          + ("herdr does not say which there are" if there is None else f"{len(there)} open in herdr" + (": " * bool(there) + few(there))))
    lost = sorted(listed(here["commit"], "hook", "guards") - listed(target["commit"], "hook", "guards"))
    if lost:
        print(f"WARNING: {called(target)} does not have these guards, and nothing will do what they do now: {', '.join(lost)}")
    want = tree(target["commit"])
    if any(s not in want for s in called_scripts()):
        print("Agents will stop for some seconds, until the installer ends: their settings run a script that is not in that version")


def ask(question):
    try:
        return input(question).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


def go_on():
    if ask("Go on? [y/N] ") not in ("y", "yes"):
        raise Stop("stopped there: nothing was changed")


# ---------- Trying a version without putting it in place ----------

AWAY = ("XDG_", "HC_", "CLAUDE", "CODEX", "HERDR", "MY_HERDR_", "GIT_")     # where the person's own folders are, or the open window


def trial_env(home):
    keep, never = ("MY_HERDR_PYTHON", "CLAUDE_CODE_GIT_BASH_PATH"), ("DBUS_SESSION_BUS_ADDRESS", "SSH_AUTH_SOCK", "WSL_INTEROP")
    env = {k: v for k, v in os.environ.items() if k in keep or not k.upper().startswith(AWAY) and k not in never}
    modules.version_managers(env, home)
    env.update(HOME=home, USERPROFILE=home, APPDATA=os.path.join(home, "AppData", "Roaming"), LOCALAPPDATA=os.path.join(home, "AppData", "Local"),
               HERDR_APP_HOME=os.path.join(home, ".config", "herdr-app"), HERDR_WINDOW="linux",        # with it, no installer looks for a window
               MY_HERDR_WINDOWS_SYSTEM32=os.path.join(home, "no-windows"))
    if WINDOWS:
        # The py of Python's install manager keeps its Pythons in LOCALAPPDATA: here it has none, and by itself it would download
        # one and write it down in the registry. So it may not, and the Python that runs this is the first of the PATH.
        path = next((k for k in env if k.upper() == "PATH"), "PATH")
        env[path] = os.pathsep.join([os.path.dirname(sys.executable), *filter(None, [env.get(path)])])
        env["PYTHON_MANAGER_AUTOMATIC_INSTALL"] = "false"
    return env


def try_out(target):
    """Installs a version with its own installer, from a clone, in a temporary home folder with the same modules: its guards run.
    It is not a cage: it is code that runs as the person, who was asked."""
    print(f"trying {called(target)} in a temporary folder…", flush=True)
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="my-herdr-update-"))
    try:
        clone, home = os.path.join(tmp, "my-herdr"), os.path.join(tmp, "home")
        git("init", "-q", "--template=", clone)
        with open(os.path.join(clone, ".git", "objects", "info", "alternates"), "w", encoding="utf-8", newline="\n") as f:
            f.write(os.path.realpath(os.path.join(TOP, git("rev-parse", "--git-path", "objects").strip())).replace("\\", "/") + "\n")
        git("switch", "-q", "--detach", target["commit"], top=clone)
        config = os.path.join(home, ".config", "my-herdr")
        os.makedirs(config)
        os.makedirs(os.path.join(home, ".claude"))
        choices = installed.read(KEPT["preferences"]())
        if choices is not None:
            with open(os.path.join(config, "preferences"), "wb") as f:
                f.write(choices)
        if claude_account.second_profile():     # a made-up one: never the person's
            os.makedirs(os.path.join(home, ".claude-second"))
            with open(os.path.join(config, "second-profile"), "w", encoding="utf-8") as f:
                f.write("~/.claude-second\n")
        if os.path.isdir(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")):
            os.makedirs(os.path.join(home, ".codex"))
        env = trial_env(home)
        code, out = run(installer(clone), env=env, cwd=clone)
        if code:
            raise Stop(tail(out) or f"its installer ended with {code}, and said nothing")
        second_pass(clone, env)
        code, out = run([sys.executable, "-I", os.path.join(clone, "scripts", "update.py"), "--help"], env=env, cwd=clone)
        if code:
            raise Stop(f"its my-update does not run, and there would be no way back: {tail(out)}")
    except (Stop, OSError, ValueError) as e:
        raise Stop(f"{called(target)} does not work on this computer, and nothing was changed: {e}")
    finally:
        away(tmp)


def away(folder):
    def again(do, name, _):     # on Windows git leaves its files read-only
        with contextlib.suppress(OSError):
            os.chmod(name, 0o700)
            do(name)
    shutil.rmtree(folder, **({"onerror": again} if WINDOWS else {"ignore_errors": True}))


# ---------- The command ----------

def check():
    state, _ = load()
    if state == "half":
        print(f"WARNING: {notice() or 'an update is at work now'}")
    a_checkout()
    versions = bring_tags()
    here, last = place({**local_tags(), **versions}), last_of(versions)
    print(f"in place: {called(here)}, in {TOP}")
    if not last:
        print("origin has no version yet")
        return 0
    base = here["version"] or before_it(here["commit"], versions)
    if base and key(base) >= key(last):
        print(f"the last version is {last}: there is nothing later")
    else:
        print(f"the last version is {last}: my-update goes to it\n\n{notes(versions[last], base, last)}")
    return 0


def update(let_in, wanted, previous):
    may_change()
    versions = bring_tags()
    here = place({**local_tags(), **versions})
    name = choose(here, versions, wanted)
    if not name:
        print(f"my-herdr is already in {wanted or 'the last version, ' + here['version']}")
        return 0
    target = {"commit": versions[name], "branch": "", "version": name}
    up = key(here["version"]) < key(name) if here["version"] else ancestor(here["commit"], target["commit"])
    want = tree(target["commit"])
    if any(f"scripts/{n}" not in want for n in ("update.py", "install.py", "installed.py")):
        raise Stop(f"{name} is from before my-update, which could not bring you back from it")
    refuse_in_the_way(want, name)
    nothing_open(here, target)
    tell(here, target, up)
    go_on()
    try_out(target)
    may_change()        # the question and the trial took a while
    if place({})["commit"] != here["commit"]:
        raise Stop("the checkout moved meanwhile: run my-update again")
    nothing_open(here, target)
    journey = begin(here, target, up, previous)
    with whole_steps():
        return carry(journey, let_in, "switch", first=True)


def undo_last(let_in, journey):
    if not journey:
        raise Stop("there is no update to go back from")
    if journey["checkout"] != TOP:
        raise Stop(f"the last update was of {journey['checkout']}: run its my-update")
    may_change()
    before, now = journey["from"], journey["to"]
    old, new = agree(journey)
    if not old:
        raise not_put(before)
    if place({})["commit"] != now["commit"]:
        raise Stop(f"the checkout has moved since that update, which left it in {called(now)}: it is in {called(place(local_tags()))}")
    names = {"preferences": "your choices", "modules": "which modules are installed", "record": "what is installed"}
    changed = [f"{names[n]} ({KEPT[n]()})" for n, d in digests().items() if d != journey["after"].get(n)]
    if changed:
        raise Stop(f"since that update this has changed, and going back would undo it: {', '.join(changed)}. To go to that version with things as they "
                   f"are now: my-update --to {before['version'] or '<version>'}")
    refuse_in_the_way(tree(before["commit"]), called(before), left=True)
    nothing_open(now, before)
    if not new:
        left_behind(now)
    tell(now, before, not journey["up"])
    go_on()
    may_change()
    nothing_open(now, before)
    journey["program"] = keep_program()
    journey["left"] = journey["after"]["preferences"]
    journey["state"] = "check"      # as if the last step of that update had just failed
    with whole_steps():
        if not go_back(journey, let_in):
            return 1
    print(f"my-herdr is in {called(before)} again")
    reload_window()
    return 0


def go_on_with(let_in, journey):
    """An update that was cut short: back, or to its end."""
    a_checkout()
    before, after, state = journey["from"], journey["to"], journey["state"]
    old, new = agree(journey)
    print(f"An update of {TOP} from {called(before)} to {called(after)} was cut short, in the step: {state}")
    if git("rev-parse", "HEAD").strip() not in (before["commit"], after["commit"]):
        raise Stop(f"the checkout is in {called(place(local_tags()))} by now. Put it in one of the two (git switch --detach {before['commit'][:9]}) and run "
                   "my-update again")
    kind, record, _ = installed.load()
    out = not any(u["kind"] in ("hook", "link", "hardlink") and u["checkout"] == TOP.replace("\\", "/") and u["origin"] == "ours" for u in record["units"])
    if kind in ("broken", "newer") or out and called_scripts():     # the record was lost: my-unlink would have taken the hooks too
        is_the_installed_one()
    if not out:
        refuse_lost()
    every_profile()
    known = installed.known(installed.joined(json.loads(journey["before"]["record"] or '{"units": []}')))
    others = {u["checkout"] for i, u in installed.known(record).items() if u["checkout"] != TOP.replace("\\", "/") and i not in known}
    if others:
        raise Stop(f"another checkout was installed since then: {', '.join(sorted(others))}. Run its my-unlink, or the installer of this one, first")
    if out:
        print("my-unlink took my-herdr out since then: only the checkout and your choices can be put back as they were")
    can = {"b": f"back to {called(before)}"} if old else {}
    if new and not out and (old or state not in BACK):      # from there, to go on is to go back first
        can["f"] = f"go on to {called(after)}"
    if not can:
        raise not_put(before)
    for where, fine in ((before, old), (after, new)):
        if not fine:
            left_behind(where)
    answer = ask("".join(f"{k}: {what}, " for k, what in can.items()) + "anything else: leave it as it is ")
    if answer not in can:
        raise Stop("left as it is: run my-update again")
    nothing_open(before, after)
    unlock()
    with whole_steps():
        if answer == "b":
            if not go_back(journey, let_in, out):
                return 1
            print(f"my-herdr is in {called(before)} again")
            if not out:
                reload_window()
            return 0
        if state in BACK:
            print(f"first, back to {called(before)}")
            try:
                back(journey, let_in)
            except (Stop, OSError, ValueError) as e:
                raise Stop(f"{e}. It is half done: run my-update again")
        there = git("rev-parse", "HEAD").strip() == after["commit"]
        return carry(journey, let_in, "install" if there and state in FORWARD[1:] else "switch", way_back=old)


def main(argv):
    global TOP
    wanted = argv[1] if len(argv) == 2 and argv[0] == "--to" and NAME.fullmatch(argv[1]) else None
    if argv in (["-h"], ["--help"]):
        print(modules.help_text(__doc__))
        return 0
    if argv not in ([], ["--check"], ["--back"]) and not wanted:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    try:
        state, journey = load()
        if state == "half" and not os.path.isdir(journey["checkout"]):
            raise Stop(f"{path()} is of an update of {journey['checkout']}, which is not there: nothing can go on with it. If it is not coming back "
                       "(a disk that is not mounted would), delete that file, and run my-update from the checkout that is installed")
        if TOP == os.path.realpath(cache("program")):       # the copy: it is about the checkout of that update
            if state != "half":
                raise Stop("that update has ended: run my-update again")
            TOP = journey["checkout"]
        if argv == ["--check"]:
            return check()
        a_person()
        installer(TOP)
        with alone() as let_in:
            state, journey = load()
            if state in ("broken", "newer"):
                raise Stop(f"{path()} " + ("cannot be read. It says which version there was before the last update: if none was cut short, delete it"
                                           if state == "broken" else "was written by a newer my-herdr than this one"))
            if state == "half" and journey["checkout"] != TOP:
                raise Stop(f"an update of {journey['checkout']} was left half done: run its my-update first")
            if state == "half":
                return go_on_with(let_in, journey)
            return undo_last(let_in, journey) if argv == ["--back"] else update(let_in, wanted, journey if journey and journey["checkout"] == TOP else None)
    except (Stop, OSError, ValueError) as e:
        print(f"my-update: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nmy-update: stopped there", file=sys.stderr)
        return 1


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="backslashreplace", line_buffering=True)
    sys.exit(main(sys.argv[1:]))

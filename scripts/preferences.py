#!/usr/bin/env python3
"""The person's choices, in one file outside the repo: ~/.config/my-herdr/preferences.

  preferences.py get <name>            the value written in the file (exit 1 if it is not there)
  preferences.py set <name> <value>    writes it, keeping comments, order and unknown names
  preferences.py set module.<name> on|off   turns a module on or off, once you run the installer again (scripts/link.sh, or
                                       scripts/link.ps1 on native Windows)
  preferences.py unset <name>          forgets the value. A module that you take out needs off: without a value it stays
  preferences.py feedback              six lines: mode, root, repo, remote, push, problem
  preferences.py modules               one line per module: <module> on|off
  preferences.py set account.main <name>   what you call an account: account.main and account.second (Claude),
                                       account.codex and account.agy (the main account of each)
  preferences.py set account.pick main|usage   the Claude account of a new agent when nobody names one: always the main one
                                       (what a new person has), or the one with more room in its limits
  preferences.py mode off|local|repo [<folder> [<url>]]    where the notes go (what `fric --mode` runs)

`name=value` lines; `#` starts a comment line; the value is everything after the first `=`, without quotes.
Never a credential. A wrong value is an error, never a silent default. Exit: 0 ok, 1 problem, 2 usage.

A checkout that tracks feedback/ belongs to a computer from before this file existed: there, and only there, a missing
name means what the computer did then (notes in the checkout, pushed by the computer's name, every module on). A clone
of the public edition has no feedback/, so nothing turns on by itself.
"""
import hashlib, json, os, re, struct, subprocess, sys
from typing import NamedTuple

USAGE = __doc__.split("\n\n")[1]
REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MODES, PUSH = ("off", "local", "repo"), ("ask", "auto")
# Module -> on for a new person. core is always on.
MODULES = {"core": True, "guards": True, "parallel": True, "tests": True, "machines": False, "accounts": False,
           "codex": False, "versions": False}
GIT_PLACE = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_CEILING_DIRECTORIES",
             "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS")
PICKS = ("main", "usage")
AUTO_NAMES = ("personal", "server")     # from before: computers with these names pushed on their own
# Accounts. The identifiers are fixed and used inside: main (a tool's default folder) and second (the second Claude
# profile). The label is what the person sees and types: account.<x>, else (new person, computer from before):
LABELS = {"main": ("main", "work"), "second": ("second", "personal")}
TOOL_LABELS = {"codex": ("main", "work"), "agy": ("main", "personal")}      # the main account of Codex and Antigravity


class Feedback(NamedTuple):
    mode: str       # off, local, repo
    root: str       # the folder with one subfolder per computer
    repo: str       # the git repo the notes are committed in ("" unless mode is repo)
    remote: str     # the only URL they may be pushed to ("" on a computer from before: not checked)
    push: str       # off, ask, auto
    problem: str    # why nothing may be written, or ""


def config_dir():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "my-herdr")


def default_path():
    return os.path.join(config_dir(), "preferences")


def _lines(path):
    try:
        with open(path, encoding="utf-8-sig") as f:     # Notepad: BOM and CRLF
            text = f.read()
        # Only line ends end a line: str.splitlines also cuts at U+2028 and others, which a value may carry.
        return text.removesuffix("\n").split("\n") if text else []
    except FileNotFoundError:
        return []
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not UTF-8")


def _name(line):
    s = line.strip()
    return None if not s or s.startswith("#") else s.partition("=")[0].strip()


def load(path=None):
    path, got = path or default_path(), {}
    for n, line in enumerate(_lines(path), 1):
        name = _name(line)
        if name is None:
            continue
        if not name or "=" not in line:
            raise ValueError(f"{path}, line {n}: expected name=value")
        if name in got:
            raise ValueError(f"{path}, line {n}: {name} is there twice")
        got[name] = line.partition("=")[2].strip()
    return got


def save(changes, path=None):
    """Writes the changes ({name: value, or None to remove it}) in one step; the rest of the file stays."""
    path = path or default_path()
    load(path)      # a broken file is not rewritten
    for name, value in changes.items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", name) or (value is not None and re.search(r"[\0\r\n]", value)):
            raise ValueError(f"not a valid name or value: {name}")
    left, out = dict(changes), []
    for line in _lines(path):
        name = _name(line)
        if name not in changes:
            out.append(line)
        elif left.pop(name) is not None:
            out.append(f"{name}={changes[name]}")
    out += [f"{n}={v}" for n, v in left.items() if v is not None]
    import tempfile     # slow to import, and the status line imports this module on every render
    target = os.path.realpath(path)     # a linked file stays a link
    os.makedirs(os.path.dirname(target), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".preferences-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(line + "\n" for line in out))
        os.replace(tmp, target)
    except BaseException:
        os.unlink(tmp)
        raise


def _git(folder, *args):
    # A git hook or an alias exports GIT_DIR and others: they would answer for another repo, whatever -C says. fric.sh
    # exports GIT_LITERAL_PATHSPECS: with it ":(top)feedback" matches nothing, and an old computer reads as a new one.
    env = {k: v for k, v in os.environ.items() if k not in GIT_PLACE}
    try:
        r = subprocess.run(["git", "-C", folder, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else None


def _index_tracks(code_repo, folder):
    """Whether git's index has a file in that folder, read without git (gitformat-index, versions 2 to 4). None if this
    cannot tell: no index, damaged or SHA-256 (the checksum), or split in two files."""
    git_dir = os.path.join(code_repo, ".git")
    try:
        if os.path.isfile(git_dir):     # a worktree
            with open(git_dir, encoding="utf-8") as f:
                git_dir = os.path.join(code_repo, f.read().partition("gitdir:")[2].strip())
        with open(os.path.join(git_dir, "index"), "rb") as f:
            data = f.read()
        magic, version, count = struct.unpack_from(">4sII", data)
        if magic != b"DIRC" or version not in (2, 3, 4) or hashlib.sha1(data[:-20]).digest() != data[-20:]:
            return None
        at, name = 12, b""
        for _ in range(count):
            start = at
            at += 64 if version > 2 and data[at + 60] & 0x40 else 62    # stat, hash, flags (and more flags)
            cut = 0
            if version == 4:    # how much of the previous name to drop, then the rest of this one
                byte = data[at]
                at, cut = at + 1, byte & 127
                while byte & 128:
                    byte = data[at]
                    at, cut = at + 1, (cut + 1) << 7 | byte & 127
            end = data.index(b"\0", at)
            name = (name[:len(name) - cut] if version == 4 else b"") + data[at:end]
            if name.startswith(folder):
                return True
            at = end + 1 if version == 4 else start + (end - start + 8 & ~7)
        return None if data[at:at + 4] == b"link" else False
    except (OSError, ValueError, IndexError, struct.error):
        return None


def from_before(code_repo=REPO, git=True):
    """Whether the checkout tracks feedback/. If git fails there it is an error, never "a new computer": that answer
    would turn modules off. git=False starts no process (the status line, on every render)."""
    if not os.path.lexists(os.path.join(code_repo, ".git")):
        return False    # a downloaded copy, not a checkout
    if not git:
        tracks = _index_tracks(code_repo, b"feedback/")
        if tracks is None:
            raise ValueError(f"cannot read git's index of {code_repo}")
        return tracks
    listed = _git(code_repo, "ls-files", "--", ":(top)feedback")
    if listed is None:
        raise ValueError(f"git cannot read {code_repo}")
    return bool(listed)


def _same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _common(folder):
    d = _git(folder, "rev-parse", "--git-common-dir")
    return d and os.path.join(folder, d)


def _in_code(folder, code_repo):
    """Whether a folder, which may not exist yet, is inside the code checkout or a worktree of it."""
    real, code = os.path.realpath(folder), os.path.realpath(code_repo)
    if os.path.normcase(real + os.sep).startswith(os.path.normcase(code + os.sep)):
        return True
    while not os.path.isdir(real):
        if os.path.dirname(real) == real:   # a drive that is not there
            return False
        real = os.path.dirname(real)
    mine, its = _common(code_repo), _common(real)
    return bool(mine and its and _same(mine, its))


def _folder(value):
    """An absolute path from a value: ~, and on Windows also Git Bash's /d/x. "" if it is not absolute."""
    if os.name == "nt":
        value = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", value)
        if re.fullmatch("[A-Za-z]:", value):
            value += "/"
    value = os.path.expanduser(value)
    absolute = os.path.isabs(value) and (os.name != "nt" or os.path.splitdrive(value)[0])
    return os.path.normpath(value) if absolute else ""


def feedback(prefs, machine="", code_repo=REPO, before=None):
    before = from_before(code_repo) if before is None else before
    mode, push = prefs.get("feedback.mode"), prefs.get("feedback.push")
    path, remote = prefs.get("feedback.path", ""), prefs.get("feedback.remote", "")

    def problem(text):
        return Feedback(mode or "off", "", "", "", "off", text)
    if mode is not None and mode not in MODES:
        return problem(f"feedback.mode is {mode!r}; it can be " + ", ".join(MODES))
    if push is not None and push not in PUSH:
        return problem(f"feedback.push is {push!r}; it can be " + ", ".join(PUSH))
    private = os.environ.get("MY_HERDR_PRIVATE") == "1"
    if mode is None and before:
        if path or remote:
            return problem("feedback.path and feedback.remote need feedback.mode")
        push = push or ("auto" if machine in AUTO_NAMES else "ask")
        return Feedback("repo", os.path.join(code_repo, "feedback"), code_repo, "", "ask" if private else push, "")
    if mode is None and (path or remote or push):
        return problem("feedback.path, feedback.remote and feedback.push need feedback.mode")
    if mode in (None, "off"):
        return Feedback("off", "", "", "", "off", "")
    if mode == "local" and not path:
        path = "~/.local/share/my-herdr/feedback"
    folder = _folder(path)
    if not folder:
        return problem("feedback.path must be " + ("an absolute path or start with ~" if path else "set in mode repo"))
    if _in_code(folder, code_repo) and not (before and mode == "repo"):
        return problem("feedback.path is in the code checkout (or a worktree of it): notes need a place of their own")
    if mode == "local":
        return Feedback("local", folder, "", "", "off", "")
    top = _git(folder, "rev-parse", "--show-toplevel")
    if not top or not _same(top, folder):
        return problem("feedback.path must be the top folder of a git repo")
    push = "off" if not remote else "ask" if private else push or "ask"
    return Feedback("repo", os.path.join(folder, "feedback"), folder, remote, push, "")


def here(name=None):
    """feedback() of this computer, now. What cannot be read is a problem, never a default."""
    try:
        return feedback(load(), machine() if name is None else name)
    except (ValueError, OSError) as e:
        return Feedback("off", "", "", "", "off", str(e))


def choose(mode, folder="", url=""):
    """`mode`: checked as a whole, then written in one step. A new repo asks before every push until the person
    writes feedback.push again: `auto` was said of another place."""
    if mode not in MODES:
        raise ValueError(f"feedback.mode is {mode!r}; it can be " + ", ".join(MODES))
    if (mode == "off" and folder) or (mode != "repo" and url):
        raise ValueError(f"too much for mode {mode}: off takes nothing, local a folder, repo a folder and a URL")
    if re.match(r"(?i)https?://[^/]*@", url):
        raise ValueError("the URL carries a user or a password: use one without them (git asks, or its credential helper)")
    changes = {"feedback.mode": mode}
    if mode != "off":
        changes.update({"feedback.path": folder or None, "feedback.remote": url or None, "feedback.push": None})
    f = feedback({k: v for k, v in changes.items() if v is not None}, machine())
    if f.problem:
        raise ValueError(f.problem + (". It takes a git repository of yours, only for the notes: git clone <its address> <folder>, and then "
                                      "fric --mode repo <folder> <its address>") * (mode == "repo"))
    save(changes)


def modules(prefs, before=None):
    """{module: on?}. An unknown module.<x> is left alone: a newer version may know it. `feedback` has no module.
    name of its own: it is on when feedback.mode is not off."""
    before = from_before() if before is None else before
    got = {}
    for name, default in MODULES.items():
        value = prefs.get("module." + name)
        if value not in (None, "on", "off"):
            raise ValueError(f"module.{name} is {value!r}; it can be on, off")
        got[name] = value == "on" if value else before or default
    if not got["core"]:
        raise ValueError("module.core cannot be off")
    if got["machines"] and not got["guards"]:
        raise ValueError("module.machines needs module.guards on")
    if "module.feedback" in prefs:
        raise ValueError("there is no module.feedback: use feedback.mode")
    mode = prefs.get("feedback.mode")
    if mode not in (None, *MODES):
        raise ValueError(f"feedback.mode is {mode!r}; it can be " + ", ".join(MODES))
    got["feedback"] = mode != "off" if mode else before
    return got


def installed(name, path=None):
    """Whether a module is installed here, for what only names it (the start-up context): the installers write
    <module>=on|off in ~/.config/my-herdr/modules. Without that file or that line, yes. Never for a guard's decision:
    a guard that is installed runs, whatever this file says."""
    try:
        with open(path or os.path.join(config_dir(), "modules"), encoding="utf-8-sig") as f:
            return not re.search(rf"^{re.escape(name)}=off\s*$", f.read(), re.M)
    except (OSError, UnicodeDecodeError):
        return True


def _labels(prefs, names, before, git):
    if before is None:
        before = any("account." + n not in prefs for n in names) and from_before(git=git)
    got = {n: prefs.get("account." + n, default[bool(before)]) for n, default in names.items()}
    for n, label in got.items():
        if not re.fullmatch("[a-z0-9][a-z0-9-]{0,19}", label):
            raise ValueError(f"account.{n} is {label!r}; it can be up to 20 of a-z, 0-9 and - (not first)")
    return got


def accounts(prefs, before=None, git=True):
    """{"main": label, "second": label}: the names of the two Claude accounts. The only copy of this rule."""
    got = _labels(prefs, LABELS, before, git)
    if got["main"] == got["second"] or got["main"] == "second" or got["second"] == "main":
        raise ValueError(f"account.main is {got['main']!r} and account.second is {got['second']!r}: they must differ, "
                         "and neither can be the other's identifier")
    return got


def account_pick(prefs, before=None):
    """main or usage: which Claude account a new agent gets when nobody names one."""
    value = prefs.get("account.pick")
    if value is None:
        return "usage" if (from_before() if before is None else before) else "main"
    if value not in PICKS:
        raise ValueError(f"account.pick is {value!r}; it can be " + ", ".join(PICKS))
    return value


def tool_accounts(prefs, before=None, git=True):
    """{"codex": label, "agy": label}: the name of each tool's main account (its default folder)."""
    return _labels(prefs, TOOL_LABELS, before, git)


def write_labels(prefs, before=None, git=True):
    """The labels for who cannot import this (the mods), one line of JSON. Written by the status line and by set and
    unset, only when they change. Returns whether it wrote."""
    text = json.dumps({"v": 1, **accounts(prefs, before, git), **tool_accounts(prefs, before, git)}) + "\n"
    folder = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "my-herdr")
    path = os.path.join(folder, "account-labels.json")
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    except (OSError, UnicodeDecodeError):
        pass
    import tempfile     # as in save
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".account-labels-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
    return True


def machine():
    try:
        with open(os.path.join(config_dir(), "machine"), encoding="utf-8-sig") as f:
            return f.read().strip()
    except (OSError, UnicodeDecodeError):
        return ""


def put(name, value):
    """`set` and `unset`: one name, checked on its own (the four feedback names are written one by one)."""
    if value is not None:
        known = ["feedback." + n for n in ("mode", "path", "push", "remote")] + ["module." + m for m in MODULES]
        known += ["account." + a for a in (*LABELS, *TOOL_LABELS, "pick")]
        if name not in known:
            raise ValueError(f"unknown name {name}; there are: " + ", ".join(known))
        allowed = {"feedback.mode": MODES, "feedback.push": PUSH, "account.pick": PICKS}.get(name)
        if allowed and value not in allowed:
            raise ValueError(f"{name} can be " + ", ".join(allowed))
    after = {k: v for k, v in {**load(), name: value}.items() if v is not None}
    if name.startswith("module."):
        modules(after)
    if name.startswith("account."):
        accounts(after), tool_accounts(after)
    save({name: value})
    if name.startswith("account."):
        write_labels(after)


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if argv in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    try:
        if len(argv) == 2 and argv[0] == "get":
            value = load().get(argv[1])
            if value is None:
                return 1
            print(value)
        elif len(argv) == 3 and argv[0] == "set":
            put(argv[1], argv[2].strip())
            if argv[1].startswith("module."):
                print(f"written: {argv[1][len('module.'):]} {argv[2].strip()}. It is your choice, and nothing is changed yet: run the installer again")
        elif len(argv) == 2 and argv[0] == "unset":
            put(argv[1], None)
            name = argv[1].removeprefix("module.")
            if name != argv[1] and name in MODULES:
                print(f"{name} is on: that is what it is when nothing is written" if modules(load())[name] else
                      f"{name} has nothing written: it is not installed, but what is installed of it stays. To take it out: "
                      f"preferences.py set module.{name} off, and run the installer again")
        elif argv == ["feedback"]:
            f = feedback(load(), machine())
            print("\n".join(f))
            return 1 if f.problem else 0
        elif 2 <= len(argv) <= 4 and argv[0] == "mode":
            choose(*(a.strip() for a in argv[1:]))
        elif argv == ["modules"]:
            print("\n".join(f"{n} {'on' if on else 'off'}" for n, on in modules(load()).items()))
        else:
            print(USAGE, file=sys.stderr)
            return 2
    except (ValueError, OSError) as e:
        print(f"preferences: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

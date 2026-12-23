"""The record of what my-herdr installed, ~/.config/my-herdr/installed.json, and the operations of an installer. Only this
module knows the shape of that file.

An installer computes its whole list of operations, shows it (show) and does that same list (run): what is shown is what
is done. If one fails, the ones already done are undone, the record included. The record is written before what is added
and after what is removed: cut short in between, it names something that is not there, which does no harm.

A unit is one thing we put somewhere: not settings.json, but each hook, rule and setting in it. What the person changes
later in that file is theirs and does not stop us from taking ours out. IDENTITY has the kinds. Its origin:
  ours      it was not there and we put it
  there     the person already had it, the same: never removed
  unknown   it cannot be told (a computer from before the record): only what points to this checkout may be removed
Nothing of the person's goes into the record: no content, no digest of their files, no value of theirs.
In doubt, it stays: something of ours left behind is a nuisance, something of the person's removed is lost."""
import contextlib, copy, hashlib, json, os, re, shutil, stat, sys, time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I does not add it
import claude_account  # noqa: E402
import claude_memory  # noqa: E402
import modules  # noqa: E402
import preferences  # noqa: E402

VERSION = 1
ORIGINS = ("ours", "there", "unknown")
# What tells a unit from another, besides its kind; the first one is a path, whole and without links in its folders. A hook
# also has the "command" we wrote (not if its origin is unknown) and a setting its "value". "file" without a "digest" is a
# settings file we created: it goes if nothing is left in it. "copy" is a .bak of ours.
# "hardlink": on native Windows, a layout or keys.json, another name of the checkout's file (target), or a copy of it if it is
# on another drive.
IDENTITY = {"hook": ("file", "event", "matcher", "script"), "rule": ("file", "list", "rule"), "setting": ("file", "key"),
            "entry": ("file", "name"), "file": ("file",), "copy": ("file",), "block": ("file",),
            "link": ("path",), "hardlink": ("path",), "folder": ("path",), "memory": ("path",), "git": ("checkout", "key")}
# What else the new ones may have. was: the target of the link of the person's that ours replaced. "copy": where the file of
# the person's that ours replaced is now. earlier: the digest, or the date, of what we wrote before this. created: whether we
# created the file (missing: it cannot be told). cut: the file did not end in a line break. The digest of a block is the one of
# our text in it (none: from before we wrote it down). time: the date of the copy, never a digest: what is in it is the person's.
HOLDS = {"link": {"target": str, "was": str, "copy": str}, "hardlink": {"target": str, "digest": str, "earlier": str, "copy": str},
         "file": {"digest": str, "earlier": str, "copy": str}, "copy": {"time": int, "earlier": int, "copy": str},
         "block": {"created": bool, "cut": bool, "digest": str, "earlier": str}, "entry": {"entry": dict}, "memory": {"target": str}, "git": {"value": str}}
WROTE = {"hook": "command", "setting": "value", "link": "target", "hardlink": "digest", "file": "digest", "copy": "time", "block": "digest",
         "entry": "entry", "memory": "target", "git": "value"}
INSIDE = ("hook", "rule", "setting", "entry", "block")      # the kinds that are something inside a file
GIT = {"pull.rebase": "true", "rebase.autoStash": "true"}     # what we set in the checkout's own git configuration
# The kinds that fate() limits in some other way: something inside a file, a link into the checkout, a .bak of one of these
# files, an empty folder, a value of GIT. Any other kind goes whole, and only from the places it is told (exact).
LIMITED = ("hook", "rule", "setting", "entry", "block", "link", "copy", "folder", "git")
BAKS = ("settings.json.bak", "CLAUDE.md.bak", "AGENTS.md.bak")


# ---------- The record ----------

def path():
    return os.path.join(preferences.config_dir(), "installed.json")


def read(name):
    """What a file has; None only if there is none. Any other failure to read it is raised."""
    try:
        with open(name, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def load():
    """(state, record, what the file has). state: fine, missing, broken or newer (a later version of my-herdr wrote it);
    in the last three the record is an empty one. The record has the names of now: joined(). A file that cannot be opened is an
    error, not a broken record."""
    data = read(path())
    record = {"v": VERSION, "checkouts": {}, "modules": {}, "units": []}
    if data is None:
        return "missing", record, data
    try:
        got = json.loads(data.decode("utf-8"))
        if type(got["v"]) is int and got["v"] > VERSION:
            return "newer", record, data
        if type(got["v"]) is int and got["v"] == VERSION and _sound(got):
            return "fine", joined(got), data
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    return "broken", record, data


def _sound(got):
    return isinstance(got["checkouts"], dict) and isinstance(got["modules"], dict) and isinstance(got["units"], list) \
        and isinstance(got.get("names", {}), dict) and all(isinstance(f, str) for f in got.get("names", {}).values()) and all(
        u["origin"] in ORIGINS and all(isinstance(u[k], str) for k in ("kind", "module", "checkout"))
        and all(isinstance(u[k], str) or (k == "matcher" and u[k] is None) for k in IDENTITY.get(u["kind"], ()))
        and all(isinstance(u[k], of) for k, of in HOLDS.get(u["kind"], {}).items() if k in u)
        for u in got["units"])


def where(unit):
    """The path of a unit of a kind this version knows; for one of git, its checkout."""
    return unit[IDENTITY[unit["kind"]][0]]


def identity(unit):
    """What tells a unit from another. One of a kind this version does not know is itself and nothing else."""
    if unit["kind"] not in IDENTITY:
        return unit["kind"], json.dumps(unit, sort_keys=True)
    return (unit["kind"], os.path.normcase(where(unit)), *(unit[k] for k in IDENTITY[unit["kind"]][1:]))


def known(record):
    """{identity: unit} of a record, for the add_ functions."""
    return {identity(u): u for u in record["units"] if u["kind"] in IDENTITY}


def ordered(units):
    return sorted(units, key=lambda u: json.dumps(identity(u)))


def joined(record):
    """A record with each thing under the name that its place has now. The person may have made a link of a file we write in, or of
    its folder (their dotfiles), or a file again of a link ("names" has what each one led to), or lead it to another file.
    What it already has of the file of now counts first, but for a rule or a setting that was not ours in the one of before: it is not
    in this one either. Of the one of before, only what is still in it."""
    named, out, inside, theirs = known(record), [], {}, {}
    for u in record["units"]:
        if u["kind"] in INSIDE or u["kind"] == "file" and "digest" not in u:
            inside.setdefault(u["file"], []).append(u)
            continue
        if u["kind"] in IDENTITY and u["kind"] != "git" and "window" not in u and _whole(where(u)):
            now = {**u, IDENTITY[u["kind"]][0]: spot(where(u))}
            if identity(now) != identity(u):
                if identity(now) in named:
                    continue
                u = named[identity(now)] = now
        out.append(u)
    files, moved = {os.path.normcase(f) for f in inside}, {}
    for file, units in inside.items():
        led = [file, *(n for n, f in record.get("names", {}).items() if f == file and _whole(n))] if _whole(file) else []
        ends = {os.path.normcase(p): p for p in map(os.path.realpath, led)}
        here = ends.pop(os.path.normcase(file), None)
        got = [[] if end in files else _moved(units, file, path) for end, path in ends.items()]
        theirs.update({identity({**u, "file": path}): u["origin"] for end, path in ends.items() if end in files
                       for u in units if u["kind"] in ("rule", "setting") and u["origin"] != "ours"})
        for u in (u for part in got for u in part or []):
            if moved.setdefault(identity(u), u)["origin"] == "ours":        # two files that are one now: what was theirs in one is theirs
                moved[identity(u)] = u
        if None in got or not got or here and os.path.lexists(file):
            out += units
    out = [{**u, "origin": theirs[identity(u)]} if u["origin"] == "ours" and identity(u) in theirs else u for u in out + list(moved.values())]
    return {**record, "units": ordered(out)}


def _whole(path):
    """Whether a path is as we write them; one that is not stays as it is, and within() does not take it."""
    return os.path.isabs(path) and os.path.normpath(path) == path


def _moved(units, file, real):
    """The units of a file, all of them, for the one that its name leads to now; None if that one cannot be read. If the hooks, the entry
    or the block are there as we wrote them, it is the same file by another name. If not, it may be another one, of the person's:
    nothing in a rule or a setting says whose it is, so it is unknown."""
    if not os.path.isfile(real):
        return None
    try:
        has = None if units[0]["kind"] == "block" else json.loads(read(real).decode("utf-8-sig"))
        there = [(u, current(u, has)) for u in ({**u, "file": real} for u in units)]
    except (OSError, ValueError, AttributeError, TypeError, KeyError, RecursionError):
        return None
    wrote = [now is not None and (block_digest(now) if u["kind"] == "block" else now) == u.get(WROTE[u["kind"]])
             for u, now in there if u["kind"] in ("hook", "entry", "block")]
    same, out = bool(wrote) and all(wrote), []
    ours = same and os.path.normcase(spot(file)) == os.path.normcase(real)      # only its folder has another name; or the person put it there
    for u, now in there:
        if now is None or u["kind"] == "file" and not ours:
            continue
        if u["kind"] == "block" and not ours:
            u["created"] = False
        if u["kind"] in ("rule", "setting") and u["origin"] == "ours" and not same:
            u["origin"] = "unknown"
        out.append(u)
    return out


def updated(record, files, units, states, checkout, commit, names=()):
    """The record once these files (or links, or folders) have these units; the other units stay. states: {module: on|off|-}. names:
    the files we write in, as the person names them: the ones that lead to another, and to which, are written down (joined)."""
    here, new = {os.path.normcase(f) for f in files}, {identity(u) for u in units}
    units = ordered([u for u in record["units"] if u["kind"] not in IDENTITY
                     or os.path.normcase(where(u)) not in here and identity(u) not in new] + units)
    commits = {**record["checkouts"], checkout: commit or record["checkouts"].get(checkout, "")}
    led = {**record.get("names", {}), **{n: os.path.realpath(n) for n in map(os.path.abspath, names)}}
    written = {u["file"] for u in units if u["kind"] in INSIDE}
    led = {n: f for n, f in led.items() if f in written and os.path.normcase(n) != os.path.normcase(f)}
    return {"v": VERSION, "checkouts": {c: x for c, x in commits.items() if c == checkout or any(u["checkout"] == c for u in units)},
            "modules": {m: "on" if states[m] == "on" else "off" for m in modules.NAMES}, "units": units, **({"names": led} if led else {})}


def lost(path):
    """The link that leads to nothing now in a path, itself or a folder above it; None if there is none, also if the path is just not
    there. By what is there and not by islink: for Python a junction is not a link."""
    while not os.path.lexists(path) and path != os.path.dirname(path):
        path = os.path.dirname(path)
    return path if os.path.lexists(path) and not os.path.exists(path) else None


def behind(units, names):
    """The links that lead to nothing now with something of these units behind them. names: the files and folders we write in, as the
    person names them: one that was a link already when we installed has only its real path in the units. Not for what my-unlink
    never takes out: what was theirs, and a file that may be."""
    ends, out = [(os.path.realpath(n), lost(n)) for n in names if lost(n)], set()
    for u in units:
        if u["kind"] not in IDENTITY or u["kind"] == "git" or "window" in u or u["origin"] == "there" or u["kind"] == "file" and u["origin"] == "unknown":
            continue
        place = where(u) if u["kind"] in INSIDE or u["kind"] == "file" and "digest" not in u else os.path.dirname(where(u))    # a link of ours may lead to nothing
        out |= {lost(place), *(link for end, link in ends if below(place, end))}
    return sorted(out - {None})


def refuse_lost(record, units=None, then="run the installer again"):
    """Stops if something of the record is behind a link that leads to nothing now, as with a disk that is not mounted: whoever goes on
    writes another file there or takes it for gone, and it would come back with our guards and nobody knowing that they are ours.
    units: only these ones."""
    app, claude, commands, codex = claude_account.places()
    folders = dict.fromkeys(f for f in (claude, claude_account.WORK, claude_account.second_profile()) if f)
    names = [app, commands, codex, *folders, *(os.path.join(app, n) for n in ("mods", "layouts", "themes", "programs.json")),
             *(os.path.join(codex, n) for n in ("skills", "AGENTS.md")), *(os.path.join(f, n) for f in folders for n in ("skills", "CLAUDE.md", "settings.json"))]
    links = behind(record["units"] if units is None else units, [*names, *record.get("names", {})])
    if links:
        raise ValueError("; ".join(f"{shown(p)} leads to nothing now ({shown(os.path.realpath(p))})" for p in links)
                         + ": what my-herdr put there cannot be seen, and it would be forgotten. Bring that back (a disk that is not mounted?) or, "
                           f"if it is gone for good, remove the link. Then {then}")


# ---------- Links ----------
# These two, and claude_memory's is_link, link_target, make_link and remove_link that they call, are the only ones that read,
# make and remove a link. On native Windows a link is a junction.

def link_at(path):
    """The target of the link in path, as it is written; None if there is nothing there; False if it is something else."""
    if claude_memory.is_link(path):
        return claude_memory.link_target(path)
    return False if os.path.lexists(path) else None


def put_link(path, target, to_file=False):
    """target: None removes the link. One that is there is replaced in one step; nothing else is ever overwritten. to_file: on
    Windows, to bring back a symbolic link to a file: never a junction."""
    windows, there = claude_memory.WINDOWS, link_at(path)
    if target is None:
        claude_memory.remove_link(path)
    elif to_file:
        os.symlink(target, path)
    elif windows and there:
        claude_memory.junction_to(path, target)
    elif there is None and not windows:
        claude_memory.make_link(target, path)
    else:       # a junction is made in two steps, an empty folder first: never where somebody could take it for the person's
        tmp = path + ".my-herdr-tmp"
        if link_at(tmp) or windows and os.path.isdir(tmp):      # left by a run that was cut short; one with files is not removed
            claude_memory.remove_link(tmp)
        try:
            claude_memory.make_link(target, tmp)
            patiently(os.rename if windows else os.replace, tmp, path)
        except BaseException:
            if link_at(tmp):
                claude_memory.remove_link(tmp)
            raise


def patiently(do, *args):
    """On Windows another program may hold a file for a moment: a few short tries, and then the error, as modules.replace."""
    for wait in (0.05, 0.1, 0.2, 0.4, None):
        try:
            return do(*args)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def same_link(a, b):
    """Whether two targets, as link_at() gives them, are one: on Windows c: and C: are, and a separator at the end is nothing."""
    return a == b or claude_memory.WINDOWS and bool(a) and bool(b) and claude_memory.same_path(a, b)


def spot(path):
    """A path with the links of its folders resolved, but not itself: two names of one place are one unit."""
    path = os.path.abspath(path)
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def below(path, folder):
    """Whether a path is that folder or something in it. Both whole."""
    path, folder = os.path.normcase(path), os.path.normcase(folder)
    return path == folder or path.startswith(os.path.join(folder, ""))


def leads(path, target, checkout):
    """Whether a link in path with that target leads into this checkout, as it is written or once resolved."""
    there = os.path.join(os.path.dirname(path), target)
    return below(os.path.normpath(there), checkout) or below(os.path.realpath(there), os.path.realpath(checkout))


def of_a_checkout(path, target, source):
    """Whether a link is one that a my-herdr made, this one or another: it leads into a checkout, or into nothing any more
    and ends in the `source` that we link there. Any other is the person's."""
    there = folder = os.path.realpath(os.path.join(os.path.dirname(path), target))
    while folder != os.path.dirname(folder):
        if any(os.path.isfile(os.path.join(folder, "claude", f"settings.{name}.json")) for name in ("my-herdr", "mi-herdr")):
            return True
        folder = os.path.dirname(folder)
    return not os.path.exists(there) and there.replace("\\", "/").endswith("/" + source)


# ---------- The block in CLAUDE.md or AGENTS.md ----------
# The same as scripts/link.sh and scripts/unlink.sh always did, line by line.

BEGIN, END = "<!-- my-herdr:start (managed by my-herdr/scripts/link.sh) -->", "<!-- my-herdr:end -->"
OLD_BEGIN, OLD_END = "<!-- mi-herdr:inicio", "<!-- mi-herdr:fin -->"


def _lines(data):
    lines = data.decode("utf-8", "surrogateescape").split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def _bytes(lines):
    return "".join(x + "\n" for x in lines).encode("utf-8", "surrogateescape")


def _no_end(start, end):
    return ValueError(f'the my-herdr block starting at line {start} has no end marker (expected "{end}")')


def with_block(data, text):
    """What a file has, with our block, of this text, in the place of the one there was, or at the end."""
    block, out, start, end = [BEGIN, *_lines(text), END], [], 0, ""
    for n, line in enumerate(_lines(data), 1):
        mark = line.rstrip("\r")
        if mark == BEGIN or mark.startswith(OLD_BEGIN):
            if start:       # a start without its end would swallow what comes after it
                raise _no_end(start, end)
            start, end = n, END if mark == BEGIN else OLD_END
            out += block
            block = []
        elif mark in (END, OLD_END):
            start = 0
        elif not start:
            out.append(line)
    if start:
        raise _no_end(start, end)
    return _bytes(out + (["", *block] if block else []))


def block_in(data):
    """The text of our block in a file; None if it has none. The one of the old mi-herdr does not count."""
    lines = [x.rstrip("\r") for x in _lines(data)]
    if BEGIN not in lines:
        return None
    start = lines.index(BEGIN)
    if END not in lines[start:] or BEGIN in lines[start + 1:lines.index(END, start)]:
        raise _no_end(start + 1, END)
    return "\n".join(lines[start + 1:lines.index(END, start)])


def block_digest(text):
    return digest(text.encode("utf-8", "surrogateescape"))


def without_block(data, cut=False):
    """What a file has, without our block and the empty line before it. cut: the file did not end in a line break."""
    while block_in(data) is not None:
        lines = _lines(data)
        marks = [x.rstrip("\r") for x in lines]
        start = marks.index(BEGIN)
        before, after = lines[:start], lines[marks.index(END, start) + 1:]
        if before and before[-1] == "":
            del before[-1]
        data = _bytes(before + after)
        if cut and not after:
            data = data[:-1]
    return data


# ---------- Uninstalling ----------

def digest(data):
    return hashlib.sha256(data).hexdigest()


def current(unit, settings=None):
    """What there is now of a unit; None: nothing. A hook, a rule, a setting or an entry: its command, its text or its value in
    settings, what its file has (None if there is none); a settings file: all that is in it. A link and the shared memory:
    the target. A file, or a hard link: its digest. A copy: its date. A folder: the names in it. A block: its text. False: there is
    something else in its place."""
    kind = unit["kind"]
    if kind in ("link", "memory"):
        return link_at(unit["path"])
    if kind == "git":
        return preferences._git(unit["checkout"], "config", "--local", "--get", unit["key"])
    if kind in ("folder", "copy", "hardlink") or kind == "file" and "digest" in unit:
        path = where(unit)
        if link_at(path) is None:
            return None
        if link_at(path) or not (os.path.isdir if kind == "folder" else os.path.isfile)(path):
            return False
        return sorted(os.listdir(path)) if kind == "folder" else os.stat(path).st_mtime_ns if kind == "copy" else digest(read(path))
    if kind == "block":
        data = read(unit["file"])
        return None if data is None else block_in(data)
    if settings is None:
        return None
    if kind == "hook":
        there = [h.get("command") for event, matcher, h in modules.hooks_of(settings)
                 if (event, matcher, modules.command_script(h)) == (unit["event"], unit["matcher"], unit["script"])]
        return unit.get("command") if unit.get("command") in there else there[0] if there else None
    if kind == "rule":
        return unit["rule"] if unit["rule"] in settings.get("permissions", {}).get(unit["list"], []) else None
    if kind == "entry":
        programs = settings.get("programs")
        return programs.get(unit["name"]) if isinstance(programs, dict) else None
    return settings.get(unit["key"]) if kind == "setting" else settings


def installable(unit, source):
    """Whether my-herdr puts such a rule, setting, entry, copy or git value, or did, or makes a link to there: a record that
    somebody edited may name any other."""
    kind = unit["kind"]
    if kind == "rule":
        return any(unit["rule"] in lists.get(unit["list"], []) for lists in (source["permissions"], source["remove"], source.get("retired", {})))
    if kind == "setting":
        return unit["key"] in source.keys() - {"_comment", "permissions", "hooks", "remove", "retired"}
    if kind == "entry":
        return "entry" not in unit or runs_my_claude(unit["entry"])
    if kind in ("link", "hardlink"):
        return "target" not in unit or leads(unit["path"], unit["target"], unit["checkout"])
    return os.path.basename(unit["file"]) in BAKS if kind == "copy" else kind != "git" or GIT.get(unit["key"]) == unit.get("value")


def runs_my_claude(entry):
    run = entry.get("run") if isinstance(entry, dict) else None
    return isinstance(run, list) and run[:1] == ["my-claude"]


def within(unit, roots):
    """Whether a unit is in one of these folders, or is one of these files; a folder may also be above one, as ~/.local is.
    What is in the checkout's git configuration is."""
    path = where(unit)
    if unit["kind"] == "git":
        return True
    if not os.path.isabs(path) or os.path.normpath(path) != path:      # we never write one like that
        return False
    path, roots = spot(path), [os.path.realpath(r) for r in roots]
    return any(below(path, r) or unit["kind"] == "folder" and below(r, path) for r in roots)


def fate(unit, now, checkout, source, roots=(), confirmed=False, exact=()):
    """What uninstalling this checkout does with a unit: remove, keep, changed (the person changed it: it stays, and the
    person is told) or gone (nothing to do). now: current(); for a settings file or a folder, what is left once our units
    are out. source: our settings (settings.my-herdr.json). roots: the folders this installer writes in, and the files it
    writes in elsewhere, through a link: what is not there stays, whatever the record says. confirmed: a person typed the
    code that takes the guards out (modules.confirm_guards_off); without it, the guards and our deny rules stay. exact:
    {kind: [path]}, the only places of what goes whole (all that is not LIMITED): a record that somebody edited may name any
    other file. One with settings of Claude Code stays, whatever its name: it may have the guards of another checkout."""
    kind, script = unit["kind"], unit["kind"] == "hook" or unit.get("key") == "statusLine"
    if kind not in IDENTITY or unit["checkout"] != checkout or unit["origin"] == "there" or not installable(unit, source) \
            or not within(unit, roots):
        return "keep"
    if now is None and not (unit["origin"] == "ours" and aside(unit)):
        return "gone"
    if kind not in LIMITED and (kind != "file" or "digest" in unit) and (not listed(unit, exact) or now and kind != "memory" and guarded(where(unit))):
        return "keep"
    if now is None:     # with what was the person's still beside it: a cut left it there, or somebody took ours away
        return "remove"
    guard = kind == "hook" and unit["script"] in modules.hook_names(modules.load(), "guards")
    if not confirmed and (guard or kind == "rule" and unit["list"] == "deny"):
        return "keep"
    if unit["origin"] == "unknown":
        here = points(now, checkout) if script else kind == "entry" and runs_my_claude(now) \
            or kind == "link" and bool(now) and leads(unit["path"], now, checkout)
        return "remove" if here else "keep"
    if kind == "folder" or kind == "file" and "digest" not in unit:
        return "remove" if now in ([], {}) else "keep"
    if kind == "rule" or kind == "block" and "digest" not in unit:
        return "remove"
    wrote = unit.get(WROTE[kind])
    if kind == "block":
        now = block_digest(now)
    if script and not points(wrote, checkout):      # we never write that: somebody edited the record
        return "keep"
    if kind in ("link", "memory") and now and wrote:        # the same place by another name is the same
        now, wrote = (os.path.realpath(os.path.join(os.path.dirname(where(unit)), x)) for x in (now, wrote))
    ours = digests(unit) if kind == "hardlink" else (wrote, unit.get("earlier", wrote))
    return "remove" if json.dumps(now, sort_keys=True) in (json.dumps(x, sort_keys=True) for x in ours) else "changed"


def listed(unit, exact):
    return os.path.normcase(spot(where(unit))) in (os.path.normcase(spot(p)) for p in dict(exact).get(unit["kind"], ()))


def guarded(path):
    """Whether a file has hooks or deny rules of Claude Code, of anybody's."""
    try:
        got = json.loads((read(path) or b"").decode("utf-8-sig"))
    except (ValueError, RecursionError):
        return False
    rules = got.get("permissions") if isinstance(got, dict) else None
    return isinstance(got, dict) and bool(got.get("hooks") or isinstance(rules, dict) and rules.get("deny"))


def digests(unit):
    """What a file of ours, or a hard link, has if nobody but us changed it: what we wrote or, a hard link, what the checkout's
    file has now. An edit in the checkout is in both, for they are one file; after a git pull they are two, and the old one has
    what we wrote."""
    there = unit.get("target", "")
    return [unit[k] for k in ("digest", "earlier") if k in unit] + ([digest(read(there))] if os.path.isfile(there) else [])


def points(what, checkout):
    """Whether a hook's command, or a status line, runs something of this checkout's claude/ folder."""
    command = str(what.get("command", "") if isinstance(what, dict) else what).replace("\\", "/")
    return re.search(r"(?:^|[\s\"'])" + re.escape(checkout.replace("\\", "/") + "/claude/"), command) is not None


def without(settings, units):
    """These settings without these hooks, rules, settings and entries, nor what is left empty by that."""
    left = copy.deepcopy(settings)
    for u in units:
        now, kind = current(u, left), u["kind"]
        if now is None or kind == "file":
            continue
        if kind == "hook":
            groups = left["hooks"][u["event"]]
            for g in [g for g in groups if g.get("matcher") == u["matcher"]]:
                kept = [h for h in g.get("hooks", []) if h.get("command") != now]
                if not kept and len(kept) != len(g.get("hooks", [])):
                    groups.remove(g)
                g["hooks"] = kept
            path = ("hooks", u["event"])
        elif kind == "rule":
            left["permissions"][u["list"]].remove(u["rule"])
            path = ("permissions", u["list"])
        elif kind == "entry":
            del left["programs"][u["name"]]
            path = ("programs",)
        else:
            del left[u["key"]]
            path = ()
        for depth in range(len(path), 0, -1):
            inside = left
            for name in path[:depth - 1]:
                inside = inside[name]
            if not inside[path[depth - 1]]:
                del inside[path[depth - 1]]
    return left


def as_json(settings):
    return (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode()


def taking_out_of_json(path, units):
    """[operation] that takes out of a settings file, in one step, its units whose fate() is remove. With its own `file` unit
    among them, because we created it, it goes if nothing is left."""
    data = read(path)
    before = json.loads(data.decode("utf-8-sig"))
    left = without(before, units)
    if left == before:
        return []
    names = {"hook": "- {event} hook {script}", "rule": "- {list} rule {rule}", "setting": "- {key}", "entry": "- + menu entry {name}"}
    lines = [f"{shown(path)}:", *("    " + names[u["kind"]].format(**u) for u in units if u["kind"] in names)]
    return [Write(path, data, None if left == {} and any(u["kind"] == "file" for u in units) else as_json(left), lines)]


def left_in(folders, ops):
    """{path: [name]} of what is left in each of these `folder` units once these operations are done, and the ones of them that
    are left empty are out: what fate() wants as their `now`."""
    out, gone, back = {}, set(), set()
    for op in ops:
        if isinstance(op, Move):
            gone.discard(op.to)
            back.add(op.to)
        if isinstance(op, Move) or isinstance(op, (Write, Link)) and op.after is None:
            gone.add(spot(op.path))
    for u in sorted(folders, key=lambda u: len(u["path"]), reverse=True):
        now = current(u)
        if isinstance(now, list):
            now = [n for n in now if os.path.join(u["path"], n) not in gone]
            now += [os.path.basename(p) for p in sorted(back) if os.path.dirname(p) == u["path"] and os.path.basename(p) not in now]
            if not now:
                gone.add(u["path"])
        out[u["path"]] = now
    return out


def aside(unit):
    """Where the person's file that ours replaced is, if it is still beside it, where we leave them; None if not."""
    back, path = unit.get("copy"), where(unit)
    keeps = "copy" in HOLDS.get(unit["kind"], {}) and (unit["kind"] != "file" or "digest" in unit)
    if not (keeps and back and spot(back).startswith(path + ".")):
        return None
    return back if link_at(back) is False or unit["kind"] == "copy" and link_at(back) else None     # a .bak may have been a link


def taking_out(unit):
    """[operation] that take out a unit whose fate() is remove, and bring back what it replaced. For what is inside a settings
    file: taking_out_of_json()."""
    kind, path = unit["kind"], where(unit)
    if kind == "memory":
        return [Memory(path, unit["target"], share=False)]
    if kind == "git":
        return [Git(path, unit["key"], unit["value"], None)]
    if kind == "folder":
        return [Folder(path, make=False)]
    back = aside(unit)
    theirs = [Move(back, path, [f"+ {shown(path)}: what there was before, from {shown(back)}"])] if back else []
    if theirs and link_at(path) is None:
        return theirs
    data = read(path) if kind != "link" else None
    if kind in ("file", "hardlink") and (data is None or digest(data) not in digests(unit)):
        return []       # somebody changed it since fate() looked
    if kind == "block":
        left = without_block(data, unit.get("cut", False))
        gone = unit.get("created", True) and not left.strip()       # not known: as always, with nothing left it goes
        line = f"- {shown(path)}" + (", which only had" if gone else ":") + " the my-herdr block"
        return [Write(path, data, None if gone else left, [line])]
    was = unit.get("was")
    if kind == "link":
        out = [Link(path, link_at(path), None if was is None or leads(path, was, unit["checkout"]) else was)]
    elif kind == "hardlink":
        out = [HardLink(path, data, None, [f"- {shown(path)}"], was=unit.get("target"))]
    else:
        out = [Write(path, data, None, [f"- {shown(path)}"])]
    return out + theirs


# ---------- Installing ----------
# Each one gives (the unit, or None if what is there is not ours; [operation], none if it is already as we want it), and
# add_folders and add_entry a list of units. had: known(record); who: module=, checkout=. What there was before us goes from
# the record to the new unit, also if another checkout wrote it: that is what the last one to be uninstalled gives back.

def _unit(kind, origin="ours", module="core", checkout=modules.REPO.replace("\\", "/"), **what):
    return {"kind": kind, **what, "module": module, "checkout": checkout, "origin": origin}


def _kept(old, *names):
    return {k: old[k] for k in names if old and k in old}


def _first_copy(old):
    """The first file of the person's that ours replaced, while it is there: that one comes back, whatever came later."""
    return _kept(old, "copy") if old and os.path.lexists(old.get("copy", "")) else {}


def add_link(had, path, checkout_path, source, **who):
    """A link to checkout_path/source. checkout_path: the checkout as the person names it, maybe through a link."""
    path, target, windows = spot(path), os.path.join(checkout_path, source), claude_memory.WINDOWS
    if windows:     # as a junction is read back
        target = os.path.normpath(target)
    now, unit = link_at(path), _unit("link", path=path, target=target, **who)
    old = had.get(identity(unit))
    # On Windows we only make junctions to a drive with a letter: one of the person's of another kind could not be given back.
    if now is False or windows and (os.path.islink(path) or now and not os.path.isabs(now)):
        return None, []
    theirs = now is not None and not of_a_checkout(path, now, source)
    if theirs:
        unit["was"] = now
    elif now is not None:
        unit.update(_kept(old, "was", "copy"))
    same = same_link(now, target)
    if same:
        unit["target"] = now
    return unit, [] if same else [Link(path, now, target, theirs)]


def put_aside(path):
    """What a link.ps1 from before the record left beside, the first time, if there was one of the person's: it wrote it nowhere."""
    beside = path + ".before-my-herdr"
    return {"copy": beside} if link_at(beside) is False and os.path.isfile(beside) else {}


def add_hardlink(had, path, checkout_path, source, replace=False, listed=(), **who):
    """The file checkout_path/source by another name, for what herdr reads in its own folder on native Windows. replace: a file
    of the person's is moved beside it, instead of being left alone. listed: listed_before(), if there is no record yet.
    One of ours with the same in it that is a file of its own, or another checkout's, is made one file with this one's again."""
    path, target = spot(path), os.path.normpath(os.path.join(checkout_path, source))
    with open(target, "rb") as f:
        data = f.read()
    unit = _unit("hardlink", path=path, target=target, digest=digest(data), **who)
    old, now, was = had.get(identity(unit)), current(unit), None
    for file in (target, (old or {}).get("target", target)):
        was = was or (file if one_file(path, file) else None)
    named = not old and os.path.normcase(path) in listed
    first = put_aside(path) if named else {}
    if now is False and link_at(path) and leads(path, link_at(path), unit["checkout"]):     # a link of ours, of the app in WSL mode
        return {**unit, **_first_copy(old)}, [Link(path, link_at(path), None), HardLink(path, None, data, [f"+ {shown(path)}"], target)]
    if now is None:
        return {**unit, **_first_copy(old)}, [HardLink(path, None, data, [f"+ {shown(path)}"], target)]
    if now and (was or old and old["origin"] == "ours" and now in digests(old) or named and now == unit["digest"]):
        if now == unit["digest"]:
            again = [] if one_file(path, target) or not one_drive(path, target) else \
                [HardLink(path, data, data, [f"~ {shown(path)}: one file with the checkout's again"], target, was)]
            return {**unit, **_kept(old, "earlier", "copy"), **first}, again
        return {**unit, "earlier": now, **_kept(old, "copy"), **first}, [HardLink(path, read(path), data, [f"~ {shown(path)}"], target, was)]
    if now == unit["digest"]:
        del unit["digest"]      # it is the person's
        return {**unit, "origin": "there"}, []
    if now is False or not (replace or named):
        return old, []
    beside = free(path + ".before-my-herdr")
    whose = "what it had" if named else "yours"     # one of the list: an older one of ours, or one that the person edited
    return {**unit, "copy": beside, **_first_copy(old), **first}, [
                  Move(path, beside, [f"~ {shown(path)}: {whose} is kept as {shown(beside)}"], theirs=not named),
                  HardLink(path, None, data, [f"+ {shown(path)}"], target)]


def listed_before(app):
    """The files in herdr's folder that a link.ps1 from before the record wrote down as its own, in a list among the layouts: a
    layout by its name, the others with config/ before it. As normcase leaves them."""
    names = []
    for name in (".my-herdr-links", ".mi-herdr-links"):
        names += (read(os.path.join(app, "layouts", name)) or b"").decode("utf-8-sig", "replace").splitlines()
    return {os.path.normcase(spot(os.path.join(app, n[7:] if n.startswith("config/") else os.path.join("layouts", n))))
            for n in map(str.strip, names) if n}


def add_file(had, path, data, seed=False, replace=False, before_record=False, **who):
    """A file of ours, whole. seed: only if there is none, and from then on it is the person's (herdr's settings.json).
    replace: one of the person's is moved beside it, instead of being left alone. before_record: a my-herdr that wrote no
    record was here."""
    path = spot(path)
    unit = _unit("file", file=path, digest=digest(data), **who)
    old, now = had.get(identity(unit)), current(unit)
    if now is False and link_at(path) and leads(path, link_at(path), unit["checkout"]):     # it was a link of ours once
        return unit, [Link(path, link_at(path), None), Write(path, None, data, [f"+ {shown(path)}"])]
    if now is None:
        return {**unit, **_first_copy(old)}, [Write(path, None, data, [f"+ {shown(path)}"])]
    if old and old["origin"] == "ours" and now in (old.get("digest"), old.get("earlier")):
        if seed or now == unit["digest"]:
            return {**unit, **_kept(old, "digest", "earlier", "copy")}, []
        return {**unit, "earlier": now, **_kept(old, "copy")}, [Write(path, read(path), data, [f"~ {shown(path)}"])]
    if now == unit["digest"]:
        del unit["digest"]      # it may be the person's
        return {**unit, "origin": old["origin"] if old and old["origin"] != "ours" else "unknown" if before_record else "there"}, []
    if seed or not replace or now is False:
        return old, []
    beside = free(path + ".before-my-herdr")
    return {**unit, "copy": beside, **_first_copy(old)}, [
                  Move(path, beside, [f"~ {shown(path)}: yours is kept as {shown(beside)}"], theirs=True),
                  Write(path, None, data, [f"+ {shown(path)}"])]


def add_block(had, path, text, **who):
    """Our block, of this text, in a CLAUDE.md or an AGENTS.md. ValueError if its markers are broken. One with something that
    we did not write is replaced too, for its rules have to be there: what it had stays in the copy."""
    data, unit = read(path), _unit("block", file=os.path.realpath(path), **who)
    old = had.get(identity(unit), {})
    try:
        there, after = None if data is None else block_in(data), with_block(data or b"", text)
        unit["digest"] = block_digest(block_in(after))
        now = None if there is None else block_digest(there)
        if now == unit["digest"]:
            unit.update(_kept(old, "earlier"))
        elif now and now in (old.get("digest"), old.get("earlier")):
            unit["earlier"] = now
        if there is None:
            unit["created"] = data is None
            if data and not data.endswith(b"\n"):
                unit["cut"] = True
        elif old:
            unit.update(_kept(old, "created", "cut"))
        elif without_block(data).strip():
            unit["created"] = False
    except ValueError as e:
        raise ValueError(f"{path}: {e}")
    if after == data:
        return unit, []
    # Without a digest, or in the block of the old mi-herdr, it cannot be told whether the person wrote something in it.
    unsure = OLD_BEGIN.encode() in (data or b"") or now not in (None, unit["digest"], unit.get("earlier"))
    edited = unsure and "digest" in old
    line = f"{shown(path)}: the my-herdr block" + ", which had something you wrote" * edited
    op = Write(path, data, after, [line + ("" if data is None else f" (what it had is kept in {shown(path)}.bak)")], copy=True)
    op.keeps, op.theirs = unsure, edited
    return unit, [op]


def add_entry(had, path, before, after, name, entry, **who):
    """([unit], [operation]) of an entry of herdr's + menu, and of its file if we create it. before, after: what programs.json
    has (None: there is none) and will have; entry: ours, without what the person changed in it."""
    there = ((before or {}).get("programs") or {}).get(name)
    unit = _unit("entry", file=os.path.realpath(path), name=name, entry=entry, **who)
    old = had.get(identity(unit))
    if there is not None:
        unit["origin"] = old["origin"] if old else "ours" if there == entry else "unknown"
    if unit["origin"] == "unknown":
        del unit["entry"]
    made = _unit("file", file=unit["file"], **who)
    ops = [] if before == after else [Write(path, read(path), as_json(after), [f"{shown(path)}: the + menu entry {name}"])]
    return [unit] + [made] * (before is None or identity(made) in had), ops


def add_folders(had, path, **who):
    """([unit], [operation]): the folders missing on the way to this one, the outer ones first, and the ones we had made."""
    path, units, ops = os.path.realpath(path), [], []
    while path != os.path.dirname(path):
        unit = _unit("folder", path=path, **who)
        if not os.path.isdir(path):
            ops.insert(0, Folder(path))
            units.insert(0, unit)
        elif identity(unit) in had:
            units.insert(0, unit)
        path = os.path.dirname(path)
    return units, ops


def add_memory(had, path, target, **who):
    """The second profile's memory folder, a link to the main one's. Whether it can be: claude_memory.link."""
    now = link_at(path)
    return _unit("memory", path=spot(path), target=target, **who), \
        [] if now and claude_memory.same_path(now, target) else [Memory(spot(path), target)]


def add_git(had, key, **who):
    """One of GIT, in this checkout's own configuration, if the person has no value there."""
    unit = _unit("git", key=key, value=GIT[key], **who)
    now, old = current(unit), had.get(identity(unit))
    if now is not None:
        return old, []
    if preferences._git(unit["checkout"], "rev-parse", "--git-dir") is None:       # a downloaded copy
        return None, []
    return unit, [Git(unit["checkout"], key, None, GIT[key])]


def copy_of(had, path, op=None, fresh=False, **who):
    """(the unit of <path>.bak: the one that op, a Write, is going to leave, or one of ours that is there; None: neither,
    [operation]). One of the person's is moved beside it first: with fresh, no my-herdr was in <path> before, or if the record
    knows what we left there, or if it is a link. If not, it may be ours of before the record, and op writes over it. With
    nothing to copy yet, theirs is written down, without a date, for the day there is."""
    unit = _unit("copy", file=spot(path) + ".bak", **who)
    old, now, ops = had.get(identity(unit)), current(unit), []
    if op and not op.copy and fresh and not old and now is not None:
        return {**unit, "origin": "there"}, ops
    if not (op and op.copy):
        return {**unit, **_kept(old, "time", "earlier", "copy"), "origin": old["origin"]} if old and now is not None else None, ops
    wrote, theirs = bool(old) and now in (old.get("time"), old.get("earlier")), _first_copy(old)
    if (fresh or old or now is False) and not wrote and now is not None:
        beside = free(unit["file"] + ".before-my-herdr")
        ops, theirs = [Move(unit["file"], beside, [f"~ {shown(unit['file'])}: yours is kept as {shown(beside)}"])], {"copy": beside, **theirs}
        now = None
    if op.keeps:        # without a date: never ours to delete, nor to write over
        return {**unit, "origin": "there"}, ops
    ours = now is None or wrote and old["origin"] == "ours"
    return {**unit, "time": op.time, **({"earlier": now} if ours and now else {}), **theirs, "origin": "ours" if ours else "there"}, ops


def free(path):
    """A name that nothing has: this one, or with a number."""
    name, n = path, 1
    while os.path.lexists(name):
        n += 1
        name = f"{path}-{n}"
    return name


# ---------- One installer at a time ----------

@contextlib.contextmanager
def lock(name="installer.lock", busy="another my-herdr installer is running: wait until it ends and run this again"):
    """Held from the reading of the settings to the end of the undo. Two installers of one checkout write the same: without
    it, one that fails cannot tell what the other has just put from its own, and would take the guards out. my-update has
    another one, by its name in ~/.cache/my-herdr (scripts/update.py)."""
    path = os.path.join(os.path.expanduser("~"), ".cache", "my-herdr", name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "ab") as f:         # closing it, or the end of the program, releases it; the file stays
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            raise ValueError(busy)
        yield


# ---------- Operations ----------
# An operation has do(), undo() (also after a do() that failed half way), describe() (the lines the person reads), paths()
# (what it changes) and, for what cannot be undone, by_hand(). theirs: it replaces something of the person's. adds: "link"
# or "folder", if all it does is add one: show() puts them together.

class NotRestored(Exception):
    """Something failed and a file is not as it was."""


class Write:
    """A file, whole and in one step. before: what it has (None: there is none); if by then it has something else, nothing
    is written. after: None deletes it. copy: what it had stays in <file>.bak, with the date the file had, which the record has
    too (time). how: what writes it, if not modules.replace. keeps: that copy may be all there is of something of the person's."""
    theirs, adds, keeps = False, None, False

    def __init__(self, path, before, after, lines=(), copy=False, how=None):
        self.path, self.before, self.after, self.lines, self.how = path, before, after, list(lines), how
        self.copy = path + ".bak" if copy and before is not None else None
        self.time = os.stat(path).st_mtime_ns if self.copy else None
        self.folders, self.had, self.stat, self.began, self.left = [], None, None, False, ""

    def describe(self):
        return self.lines

    def paths(self):
        return [self.path] + ([self.copy] if self.copy else [])

    def unchanged(self):
        if read(self.path) != self.before:
            self.began = False      # nothing of ours is there, so there is nothing to undo
            raise ValueError(f"{self.path} changed meanwhile: run the installer again")

    def do(self):
        self.unchanged()
        folder = os.path.dirname(os.path.realpath(self.path))
        while not os.path.isdir(folder):
            self.folders.append(folder)
            folder = os.path.dirname(folder)
        if self.copy:
            data = read(self.copy)
            self.had = data, None if data is None else os.stat(self.copy)
            modules.make_writable(self.copy)
            modules.replace(self.copy, self.before, like=self.path, mtime=self.time)
            self.unchanged()        # the copy may take a while, and an edit made meanwhile is not in it
        self.stat = None if self.before is None else os.stat(self.path)
        self.began = True
        if self.how:
            self.how()
        else:
            modules.replace(self.path, self.after, look=self.unchanged)

    def still_ours(self):
        if read(self.path) != self.after:
            self.left = "it is left as it is now" + (f"; what it had before is in {self.copy}" if self.copy else "")
            raise OSError("another program changed it meanwhile")

    def undo(self):
        """Takes back what do() wrote, and nothing else: what another program wrote since then stays."""
        if self.began:
            self.left = "delete it by hand" if self.before is None else \
                f"put back {self.copy} by hand" if self.copy else "run the installer again"
            if self.before == self.after or read(self.path) != self.before:
                put_back(self.path, self.before, self.stat, self.still_ours)
        if self.had:        # after the file itself: until then, the copy may be all there is
            self.left = f"it is as it was; only the older copy {self.copy} is not"
            put_back(self.copy, *self.had)
        for folder in self.folders:
            with contextlib.suppress(OSError):
                os.rmdir(folder)

    def by_hand(self):
        return self.left


def put_back(path, data, was, look=None):
    """What a file had, with its permissions and its date (was: its os.stat); None: there was none. look: as in modules.replace."""
    if read(path) != data:
        modules.replace(path, data, mode=was and stat.S_IMODE(was.st_mode), look=look)
    if was:
        os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))
        os.chmod(path, stat.S_IMODE(was.st_mode))


def one_file(a, b):
    """Whether two paths are names of one file."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def one_drive(a, b):
    """Whether two files are on one drive and could be one: Windows makes no other name of b without the right to write its
    attributes, which one of another account may not give. Nothing is written."""
    if claude_memory.WINDOWS:
        try:
            with claude_memory.opened(b, 0x100, 7):     # FILE_WRITE_ATTRIBUTES, shared with everybody
                pass
        except OSError:
            return False
    return os.stat(a).st_dev == os.stat(b).st_dev


def hard_link(source, path, data, look=None):
    """path becomes another name of the file source, which has this data, in one step; on another drive, a copy of it. look: as
    in modules.replace, with the same instant after it."""
    if read(source) != data:
        raise ValueError(f"{source} changed meanwhile: run the installer again")
    tmp = path + ".my-herdr-tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    modules.remove_leftover(tmp)
    try:
        os.link(source, tmp)
    except OSError:
        return modules.replace(path, data, look=look)

    def change():
        if look:
            look()
        os.replace(tmp, path)
    try:
        patiently(change)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


class HardLink(Write):
    """path becomes another name of the file source, which has `after`; after: None removes that name, and the file stays. was:
    the file it is a name of before this, if it is, so that undoing it makes them one file again."""
    def __init__(self, path, before, after, lines=(), source=None, was=None):
        super().__init__(path, before, after, lines, how=None if after is None else lambda: hard_link(source, path, after, self.unchanged))
        self.source = source
        self.was = was if was and one_file(path, was) else None

    def undo(self):
        def as_it_was():
            if read(self.path) != self.before:
                raise OSError("another program changed it meanwhile")
        if self.began and self.before == self.after and one_file(self.path, self.source):
            self.left = "run the installer again"
            modules.replace(self.path, self.before, look=self.still_ours)      # or the dates of the checkout's file would change
        super().undo()
        if self.began and self.was and not one_file(self.path, self.was):
            with contextlib.suppress(OSError, ValueError):      # it has the same: a copy does too
                hard_link(self.was, self.path, self.before, as_it_was)


class Move:
    """A file gets another name, which nothing has."""
    adds = None

    def __init__(self, path, to, lines, theirs=False):
        self.path, self.to, self.lines, self.theirs, self.began = path, to, lines, theirs, False

    def describe(self):
        return self.lines

    def paths(self):
        return [self.path, self.to]

    def do(self):
        def move():     # looked at before each try: on Linux a rename overwrites
            if os.path.lexists(self.to):
                raise ValueError(f"{self.to} is there now: run the installer again")
            os.rename(self.path, self.to)
        self.began = True
        try:
            patiently(move)
        except BaseException:
            self.began = not os.path.lexists(self.path)     # if it is still there, what has the new name is somebody else's
            raise

    def undo(self):
        def back():
            if os.path.lexists(self.path):
                raise OSError("there is another file with that name now")
            os.rename(self.to, self.path)
        if self.began and os.path.lexists(self.to):
            patiently(back)

    def by_hand(self):
        return f"rename {self.to} by hand"


class Aside(Move):
    """A record that cannot be read gets another name."""
    def __init__(self, path):
        to = free(path + ".broken")
        super().__init__(path, to, [f"WARNING: {path} cannot be read: it is kept as {to}, and a new one is written"])


class Link:
    """A link. before, after: its target; None: there is none."""
    def __init__(self, path, before, after, theirs=False):
        self.path, self.before, self.after, self.theirs, self.began = path, before, after, theirs, False
        self.adds, self.to_file = "link" if before is None else None, False

    def describe(self):
        if self.before is None:
            return [f"+ {shown(self.path)} -> {self.after}"]
        if self.after is None:
            return [f"- {shown(self.path)} (a link to {self.before})"]
        return [f"~ {shown(self.path)}: a link to {self.after}, instead of " + "yours, " * self.theirs + f"to {self.before}"]

    def paths(self):
        return [self.path]

    def do(self):
        if link_at(self.path) != self.before:
            raise ValueError(f"{self.path} changed meanwhile: run the installer again")
        self.began, self.to_file = True, claude_memory.is_file_link(self.path)
        try:
            put_link(self.path, self.after)
        except OSError as e:
            if e.filename or not getattr(e, "winerror", None):
                raise
            raise OSError(f"cannot link {self.path} to {self.after}: {e}") from e      # Windows does not say what a junction failed for

    def undo(self):
        now = link_at(self.path)
        if self.began and not same_link(now, self.before):
            if not same_link(now, self.after):
                raise OSError("another program changed it meanwhile")
            put_link(self.path, self.before, self.to_file)

    def by_hand(self):
        return "it is left as it is now; it was " + ("nothing" if self.before is None else f"a link to {self.before}")


class Folder:
    """make: a folder that is missing. Not make: one of ours goes if it is empty by then; if not, it stays. An empty one that
    cannot be removed (a terminal is in it) stays too, and nothing is undone for that. left: why it stays, for the person."""
    theirs = False

    def __init__(self, path, make=True):
        self.path, self.make, self.mode, self.began = path, make, 0, False
        self.left, self.stayed = "", set()      # stayed: the ones that could not be removed, the same set for each list: run()
        self.adds = "folder" if make else None

    def describe(self):
        return [f"+ {shown(self.path)}"] if self.make else [f"- {shown(self.path)}, if it is empty"]

    def paths(self):
        return [self.path]

    def do(self):
        if self.make and not os.path.isdir(self.path):      # writing the record may have made it
            self.began = True
            os.mkdir(self.path)
        elif not self.make and os.path.isdir(self.path):
            inside = {os.path.join(self.path, n) for n in os.listdir(self.path)}
            if inside:
                if inside <= self.stayed:
                    self.stay("it only has what could not be removed")
                return
            self.mode = stat.S_IMODE(os.stat(self.path).st_mode)
            self.began = True
            try:
                patiently(os.rmdir, self.path)
            except PermissionError as e:
                if os.listdir(self.path):       # somebody wrote in it just now
                    raise
                why = HELD if getattr(e, "winerror", 0) == 32 else e.strerror
                self.stay(f"it is empty, but it could not be removed ({why}): remove it by hand")

    def stay(self, why):
        self.left, self.began = why, False
        self.stayed.add(self.path)

    def undo(self):
        if self.began and self.make:
            with contextlib.suppress(OSError):      # something is in it by now
                os.rmdir(self.path)
        elif self.began and not os.path.isdir(self.path):
            os.mkdir(self.path)
            os.chmod(self.path, self.mode)

    def by_hand(self):
        return "make that folder by hand"


class Git:
    """A value of a checkout's own git configuration; None: there is none."""
    theirs, adds = False, None

    def __init__(self, checkout, key, before, after):
        self.checkout, self.key, self.before, self.after, self.began = checkout, key, before, after, False
        self.path = os.path.join(checkout, ".git", "config")

    def describe(self):
        return [f"{shown(self.path)}: " + (f"- {self.key}" if self.after is None else f"+ {self.key}={self.after}")]

    def paths(self):
        return [self.path]

    def now(self):
        return preferences._git(self.checkout, "config", "--local", "--get", self.key)

    def put(self, value):
        preferences._git(self.checkout, "config", "--local", *(["--unset", self.key] if value is None else [self.key, value]))
        if self.now() != value:
            raise OSError(f"git could not write {self.key} in {self.path}")

    def do(self):
        if self.now() != self.before:
            raise ValueError(f"{self.key} of {self.path} changed meanwhile: run the installer again")
        self.began = True
        self.put(self.after)

    def undo(self):
        if self.began and self.now() != self.before:
            if self.now() != self.after:
                raise OSError(f"another program changed {self.key} meanwhile")
            self.put(self.before)

    def by_hand(self):
        return f"look at {self.key} there"


class Memory:
    """The second profile's memory folder becomes a link to the main one's, with what it had merged into it, or a folder of its
    own again, a copy (scripts/claude_memory.py, which leaves copies of both: nothing in them is ever lost)."""
    theirs, adds = False, None

    def __init__(self, path, target, share=True):
        self.path, self.target, self.share = path, target, share
        self.had, self.copies, self.folders, self.now = None, [], [], None

    def describe(self):
        if self.share:
            return [f"~ {shown(self.path)}: a link to {self.target}, one Claude memory for both profiles (merged; copies of both stay)"]
        return [f"~ {shown(self.path)}: a folder of its own, a copy of {self.target}"]

    def paths(self):
        return [self.path] + ([self.target] if self.share else [])

    def look(self, *paths):
        """{path: what there is}, of both places or of these: the target of a link, {file: (size, date)} or None."""
        out = {}
        for p in paths or (self.path, self.target):
            out[p] = link_at(p) or (None if link_at(p) is None else {
                name: (s.st_size, s.st_mtime_ns) for name in claude_memory.files(p) for s in [os.lstat(os.path.join(p, name))]})
        return out

    def beside(self):
        """The copies that claude_memory leaves, and the folder it was making."""
        out = []
        for p in (self.path, self.target):
            with contextlib.suppress(FileNotFoundError):
                out += [os.path.join(os.path.dirname(p), n) for n in os.listdir(os.path.dirname(p))
                        if n.startswith(os.path.basename(p) + ".")]
        return out

    def do(self):
        for p in (self.path, self.target):
            p = os.path.dirname(p)
            while not os.path.isdir(p):
                self.folders.append(p)
                p = os.path.dirname(p)
        self.copies, self.had = self.beside(), self.look()
        try:
            failed = (claude_memory.share if self.share else claude_memory.unshare)(self.target, self.path)
        finally:
            self.now = self.look()
        if failed:
            raise OSError(f"{self.path}: could not change where the Claude memory is")

    def undo(self):
        if self.now is None:
            return
        if self.look() != self.now:     # a session writes there at any moment
            raise OSError("something was written in it meanwhile")
        new = [p for p in self.beside() if p not in self.copies]
        for p in (self.path, self.target):
            copies = [c for c in new if c.startswith(p + ".bak-")]
            if self.now[p] != self.had[p]:
                whole = copies and self.look(copies[0])[copies[0]] == self.had[p]
                if isinstance(self.had[p], dict) and self.had[p] and not whole:
                    raise OSError("the copy of what there was is not whole")       # never a worse one in its place
                if link_at(p):
                    put_link(p, None)
                elif os.path.isdir(p):
                    shutil.rmtree(p)
                if copies:
                    os.rename(copies.pop(0), p)
                elif isinstance(self.had[p], str):
                    put_link(p, self.had[p])
                elif self.had[p] is not None:
                    os.mkdir(p)
            for left in copies + [n for n in new if n == p + ".unsharing"]:     # of what is there, as it was
                shutil.rmtree(left)
        for p in sorted(set(self.folders), key=len, reverse=True):
            with contextlib.suppress(OSError):
                os.rmdir(p)

    def by_hand(self):
        return f"it is left as it is now; nothing is lost: what there was is in {self.target} and in the copies beside each one"


def save(loaded, new):
    """(the operations on the record before the changes, the ones after them), to go from what load() gave to new. Before
    them, it has what is added and still what goes."""
    (state, now, data), first, last = loaded, [], []
    if state == "fine":
        now = json.loads(data.decode("utf-8"))      # as it is written, not joined()
    if state == "broken":
        first.append(Aside(path()))
        data = None
    lines = [f"{shown(path())}: what is installed is written down here"]
    staying = {identity(u) for u in new["units"]}
    if any(u not in now["units"] for u in new["units"]):
        now = {**new, "names": {**now.get("names", {}), **new.get("names", {})}, "units": ordered(new["units"] + [u for u in now["units"] if identity(u) not in staying])}
        if not now["names"]:
            del now["names"]
        first.append(Write(path(), data, _text(now), lines))
        data, lines = _text(now), []
    if data is None or now != new:
        last.append(Write(path(), data, _text(new), lines))
    return first, last


def _text(record):
    return (json.dumps(record, indent=1) + "\n").encode()


def shown(path):
    """A path as the person reads it: on Windows, with one kind of separator."""
    return os.path.normpath(path)


READ_ONLY, HELD = "read-only", "another program has it open"


def held(path):
    """HELD, READ_ONLY (its permissions) or None: on native Windows, whether a file could be replaced now. Renaming it onto itself
    does not tell: that works if whoever has it open lets it be deleted, and replacing it does not."""
    def alone():
        with claude_memory.opened(path, 0xC0010000, 0):      # GENERIC_READ | GENERIC_WRITE | DELETE, shared with nobody
            pass
    if not claude_memory.WINDOWS or not os.path.isfile(path):
        return None
    try:
        patiently(alone)        # an antivirus lets it go in a moment
    except OSError as e:
        return {32: HELD, 5: READ_ONLY}.get(e.winerror)     # ERROR_SHARING_VIOLATION, ERROR_ACCESS_DENIED
    return None


def blocked(op):
    """(the file or folder that does not let this operation be done, READ_ONLY or HELD), or None."""
    if not isinstance(op, (Link, Folder)):
        if modules.read_only(op.path) and not (isinstance(op, Move) and ".bak" in os.path.basename(op.path)):
            return op.path, READ_ONLY
        for path in op.paths():     # also the .bak, which is made writable if it is not
            why = None if modules.read_only(path) else held(path)
            if why:
                return path, why
    folder = os.path.dirname(op.path if isinstance(op, (Link, Folder, Move)) else os.path.realpath(op.path))
    while not os.path.isdir(folder) and folder != os.path.dirname(folder):
        folder = os.path.dirname(folder)
    return None if os.access(folder, os.W_OK) else (folder, READ_ONLY)


def refuse_blocked(ops):
    """Stops before anything is written if something of the list cannot be changed, on every platform. Linux would replace a
    read-only file, but whoever marked it does not want it changed. Our own copies (.bak) do not count, nor one of the person's
    that only gets another name."""
    marked = {READ_ONLY: {}, HELD: {}}
    for path, why in filter(None, map(blocked, ops)):
        marked[why][shown(path)] = True
    lines = [f"{why}: {', '.join(marked[why])}. {what} and run the installer again"
             for why, what in ((READ_ONLY, "Make it writable"), (HELD, "Close that program")) if marked[why]]
    if lines:
        raise ValueError(". ".join(lines))


def show(ops):
    """What is going to change, for the person. The links and folders that are only added go together, one line for each
    folder; what is replaced or removed, one by one. Nothing to change, nothing to say. Gives whether it said something."""
    lines, together = [], {}
    for op in ops:
        if op.adds is None:
            lines += [[line] for line in op.describe()]
            continue
        key = op.adds, os.path.dirname(op.path) if op.adds == "link" else ""
        if key not in together:
            together[key] = []
            lines.append(together[key])
        together[key].append(op)
    for (kind, folder), those in together.items():
        names = ", ".join(os.path.basename(op.path) if folder else shown(op.path) for op in those)
        those[:] = [f"{shown(folder)}: " * bool(folder) + f"{len(those)} new {kind}{'s' * (len(those) > 1)}: {names}"]
    if lines:
        print("\n  ".join(["my-herdr changes:", *(line for part in lines for line in part)]))
    return bool(lines)

def asks(ops, first, terminal):
    """Whether "go on?" is asked: only at a terminal, and only the first time or if something of the person's is replaced."""
    return bool(ops) and terminal and (first or any(op.theirs for op in ops))


def run(ops, check=None):
    """Does them all, or none: if one fails, or the check once they are done, what was done is undone, last one first."""
    begun, stayed = [], set()
    try:
        for op in ops:
            begun.append(op)
            if isinstance(op, Folder):
                op.stayed = stayed
            op.do()
        if check:
            check()
    except BaseException as why:
        failed = []
        for op in reversed(begun):
            try:
                op.undo()
            except OSError as e:
                failed.append(f"{op.path} ({e}): {op.by_hand()}")
        if failed:
            raise NotRestored(f"{why}\nERROR: could not restore " + "; ".join(failed))
        raise

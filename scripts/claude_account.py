#!/usr/bin/env python3
"""Claude Code accounts for spawn-child.sh and issue.sh (internal helper, not on the PATH).

Accounts, by identifier: main = ~/.claude (the default profile: no CLAUDE_CONFIG_DIR) and, only if this machine
has one, second = the second profile: the folder written in ~/.config/my-herdr/second-profile (one line; ~ is
expanded, Windows paths work on Windows; absent or empty = single account). ~/.config/my-herdr/share-memory
(an empty marker) asks to share the Claude memory between both profiles (scripts/claude_memory.py). People see
and type each account's label (scripts/preferences.py, accounts()); an <account> below is a label or an identifier.

  claude_account.py names              both labels, as <main>|<second>, for a command's help.
  claude_account.py profiles           JSON: {"main": "<folder>", "second": "<folder>" | null,
                                       "share_memory": true|false} (share_memory: the marker exists and
                                       there is a second profile).
  claude_account.py profiles <account> that account's folder, one line. Exit 1 (message on stderr) for an
                                       unknown account or the second one without a second profile.
  claude_account.py account <account>  three lines: identifier, label, folder. Exit 1 as profiles.
  claude_account.py menu <file> add|remove   our entry of herdr's + menu in that programs.json.
  claude_account.py pick [<account>]   five lines: label, CLAUDE_CONFIG_DIR (empty = default), 5-hour and
                                       7-day usage of that account (empty = no data), why it was picked.
                                       MY_HERDR_CLAUDE_CONFIG=<folder> wins over the pick (the account
                                       given is still checked). Exit 1 (message on stderr) for an empty
                                       or unknown account, the second one without a second profile, or a second
                                       profile whose folder does not exist.
  claude_account.py guarded <folder>   exit 0 if that profile has the secrets-guard and publish-gate hooks (and, on
                                       native Windows, the PowerShell deny rule), or if the person turned the
                                       guards off (module.guards=off, and no profile has one).
  claude_account.py diff               what only one of the two profiles has (user MCP servers, enabled plugins,
                                       skills), names only: link.sh installs just my-herdr's own and never
                                       copies the rest (they may carry tokens). Silent with a single account
                                       or when they match.
  claude_account.py trust <cfg> <dir>  marks <dir> as trusted in the profile's .claude.json (cfg empty =
                                       default profile, ~/.claude.json), as the trust dialog does. Only the
                                       top folder of a git checkout or worktree, never /, ~ or above ~.

Usage comes from the status-line snapshots (~/.cache/my-herdr/cc/<terminal>.json and the last known
usage per account, ~/.cache/my-herdr/accounts/<account>.json; "v": 4, field "account", the identifier;
snapshots without it are an unknown account). Per account and window, the highest % among the snapshots whose
window has not reset yet (a snapshot without a reset time counts for 5 hours after it was written).
Without --account: main, unless account.pick=usage (preferences.py; on a computer from before it is usage without
writing it). By usage: an account with data beats one without; then one under its limits (5h < 90 %,
7d < 100 %) beats a full one; then one with both windows known beats one with a window unknown (no
data for that window, shown "?"); then the lower max of the 5-hour and 7-day usage; ties → main. No data
at all → main; single account (no second profile) → main. second is only picked by usage if its profile exists and is guarded. When the picked
account has no data, the newest snapshot without an account (if fresh) gives the usage, as before.
"""
import copy, glob, json, math, os, re, shlex, shutil, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I does not add it
import preferences  # noqa: E402

HOME = os.path.expanduser("~")
WORK = os.path.join(HOME, ".claude")


def conf(name):
    """A file of ~/.config/my-herdr (or $XDG_CONFIG_HOME/my-herdr)."""
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "my-herdr", name)


def places():
    """(herdr's app folder, the current Claude Code profile, the folder of the commands, Codex's folder)."""
    home = os.path.expanduser("~")
    return (os.environ.get("HERDR_APP_HOME") or os.path.join(home, ".config", "herdr-app"),
            os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude"),
            os.path.join(home, ".local", "bin"), os.environ.get("CODEX_HOME") or os.path.join(home, ".codex"))


def second_profile():
    """The second profile's folder (~/.config/my-herdr/second-profile, first line; ~ expanded; quotes and a
    BOM tolerated; / or \\ on Windows), or None: no file, an empty one, a relative path, or the default
    profile itself. claude/statusline.py has
    its own copy of this reader (a test keeps them equal)."""
    try:
        with open(conf("second-profile"), encoding="utf-8-sig") as f:
            line = f.readline().strip().strip('"').strip()
    except (OSError, UnicodeDecodeError):
        return None
    if not line:
        return None
    folder = os.path.expanduser(line)
    if not os.path.isabs(folder):   # relative: each process would resolve it elsewhere
        return None
    return None if os.path.normcase(os.path.realpath(folder)) == os.path.normcase(os.path.realpath(WORK)) else folder


def share_memory():
    """The share-memory marker exists and there is a second profile to share with."""
    return bool(second_profile()) and os.path.exists(conf("share-memory"))


def profiles():
    return {"main": WORK, "second": second_profile(), "share_memory": share_memory()}


ACCOUNTS = {k: v for k, v in profiles().items() if k in ("main", "second") and v}
_labels = {}


def labels():
    """{"main": label, "second": label}. Exits (message on stderr) on a wrong value in the preferences file."""
    if not _labels:
        try:
            _labels.update(preferences.accounts(preferences.load()))
        except (ValueError, OSError) as e:
            sys.exit(f"preferences: {e}")
    return _labels


def shown(name):
    """What the person sees for an account: its label, or the name of another profile's folder as it is."""
    return labels()[name] if name in ("main", "second") else name


NO_SECOND = ("no second Claude profile on this machine (single account): write its folder in "
             f"{conf('second-profile')} (docs/guide/modules/accounts.md)")


def not_set_up(folder):
    return (f"the second Claude profile {folder} does not exist: create it (mkdir), run scripts/link.sh (it "
            f"installs the guard hooks there), then my-claude {shown('second')} and /login")


# herdr's + menu entry for the second profile, in the machine's own programs.json (herdr app folder; never in
# the repo). Same fields as AGENTS.md's "claude-alt" example (reference/herdr-app/AGENTS.md, Programs).
# A computer from before keeps the key and the command it already had.
MENU_KEYS = ("claude-second", "claude-personal")


def menu_ours(entry):
    """An entry of link.sh or link.ps1: it runs my-claude with the second account, by any of its names."""
    run = entry.get("run") if isinstance(entry, dict) else None
    return isinstance(run, list) and len(run) == 2 and run[0] == "my-claude" and run[1] in ("second", "personal", shown("second"))


def menu_entry(progs):
    """(key, entry) to have in the + menu. An entry of ours already there keeps its key, whatever this computer is now:
    never a second one."""
    label = shown("second")
    key = next((k for k in MENU_KEYS if menu_ours(progs.get(k))), None)
    if key is None:
        try:
            key = "claude-personal" if preferences.from_before() else "claude-second"
        except ValueError as e:
            sys.exit(f"preferences: {e}")
    # The identifier goes on working if the label changes; "personal" is a name only while it is the label.
    who = "personal" if label == "personal" and key == "claude-personal" else "second"
    return key, {"name": f"Claude Code ({label})", "icon": "icons/claude.svg", "run": ["my-claude", who]}


def menu_change(path, add):
    """(what programs.json has, None if there is none; what it will have, the same if it is already right; the key; our
    entry), or None if it is left as it is, saying why. Only "run" is ours to keep; a name, icon or other field the user
    set in our entry stays. An entry with that key that runs something else is left alone, as on removal (only if it still
    runs my-claude with the second account). Everything else in the file is kept."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
        before = json.loads(text) if text.strip() else {}
    except FileNotFoundError:
        if not add:
            return
        before = None
    except (OSError, ValueError) as e:
        print(f"WARNING: {path} could not be read as JSON ({e}); leaving it alone", file=sys.stderr)
        return
    d = copy.deepcopy(before) if before is not None else {}
    progs = d.get("programs") if isinstance(d, dict) else None
    if not isinstance(d, dict) or not isinstance(progs, (dict, type(None))):
        print(f"WARNING: {path}: not an object with a \"programs\" object; leaving it alone", file=sys.stderr)
        return
    key, ours = menu_entry(progs or {})
    entry = (progs or {}).get(key)
    not_ours = f"WARNING: {path}: programs.{key} does not run my-claude {ours['run'][1]}; leaving it alone"
    if add:
        if entry is not None and not isinstance(entry, dict):
            print(f"WARNING: {path}: programs.{key} is not an object; leaving it alone", file=sys.stderr)
            return
        if entry and "run" in entry and not menu_ours(entry):
            print(not_ours, file=sys.stderr)
            return
        new = {**ours, **(entry or {}), "run": ours["run"]}
        if re.fullmatch(r"Claude Code \([a-z0-9-]+\)", str(new["name"])):   # our name, from this label or another
            new["name"] = ours["name"]
        if new != entry:
            d["programs"] = {**(progs or {}), key: new}
    else:
        if entry is None:
            return
        if not menu_ours(entry):
            print(not_ours, file=sys.stderr)
            return
        del progs[key]
    return before, d, key, ours


def menu(path, add):
    """Does what menu_change() says (creating the file if missing) and prints it. True if the file changed."""
    got = menu_change(path, add)
    if not got or got[0] == got[1]:
        return
    d, what = got[1], f"+ menu entry {got[3]['name']!r}" + ("" if add else " removed")
    real = os.path.realpath(path)   # write through a symlink, never replace it
    os.makedirs(os.path.dirname(real) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".programs.json.", dir=os.path.dirname(real) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, ensure_ascii=False)
            f.write("\n")
        if os.path.exists(real):
            os.chmod(tmp, os.stat(real).st_mode & 0o777)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print(f"updated: {path} ({what})")
    return True


def identifier(name):
    """The identifier of an account given by identifier or label. Exits (message on stderr) if this machine has no such
    account. The identifiers come first: they work even with a wrong label in the preferences file."""
    got = name if name in ("main", "second") else next((k for k, v in labels().items() if v == name), None)
    if got == "second" and "second" not in ACCOUNTS:
        sys.exit(NO_SECOND)
    if got is None:
        sys.exit(f"unknown account '{name}' ({' or '.join(shown(a) for a in ACCOUNTS)})")
    return got


NO_RESET_TTL = 5 * 3600   # a usage with no reset time is trusted this long after it was written


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def account_of(folder):
    """Account of a profile folder: main, second or the folder's name."""
    real = os.path.realpath(os.path.expanduser(folder))
    for name, path in ACCOUNTS.items():
        if real == os.path.realpath(path):
            return name
    return os.path.basename(real.rstrip(os.sep)) or real


def runnable(word):
    """A hook command's first word can run: a program on the PATH or an existing file."""
    w = os.path.expanduser(word)
    return bool(shutil.which(w)) or os.path.isfile(w)


def on_windows():
    return os.name == "nt"


def guarded(folder):
    """The profile's settings.json has the secrets guard and the publish gate as PreToolUse hooks for
    Bash (group without matcher, "*", or a matcher matching Bash; old or new script name, from any
    checkout) whose script exists and whose interpreter (the command's first word: a name on the PATH or
    an existing file) does too, and hooks are not switched off ("disableAllHooks": true). On native Windows also the
    deny rule "PowerShell": no hook reads that tool."""
    return guarded_file(os.path.join(folder, "settings.json"))


def guarded_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return False
    if isinstance(d, dict) and d.get("disableAllHooks") is True:
        return False
    if on_windows():
        rules = d.get("permissions") if isinstance(d, dict) else None
        deny = rules.get("deny") if isinstance(rules, dict) else None
        if not isinstance(deny, list) or "PowerShell" not in deny:
            return False
    kind = {"secrets_guard.py": "s", "guardian_secretos.py": "s", "publish_gate.py": "p", "permiso_publicar.py": "p"}
    found = set()
    hooks = d.get("hooks") if isinstance(d, dict) else None

    def for_bash(m):
        if not m or m == "*":
            return True
        try:
            return re.fullmatch(str(m), "Bash") is not None
        except re.error:
            return False

    for g in (hooks.get("PreToolUse") or []) if isinstance(hooks, dict) else []:
        if not isinstance(g, dict) or not for_bash(g.get("matcher")):
            continue
        for h in g.get("hooks") or []:
            c = str(h.get("command", "")) if isinstance(h, dict) else ""
            try:
                words = shlex.split(c)
            except ValueError:
                words = c.split()
            if not words or not runnable(words[0]):
                continue
            for w in words:
                w = w.replace("\\", "/")
                k = kind.get(w.rsplit("/", 1)[-1])
                if k and os.path.isfile(os.path.expanduser(w)):
                    found.add(k)
    return found == {"s", "p"}


def accepted(folder):
    """guarded, or without guards because the person turned them off: module.guards=off and, as proof that it was
    confirmed, our hooks installed and no guard in any profile (scripts/modules.py, guards_off)."""
    if guarded(folder):
        return True
    try:
        if preferences.load().get("module.guards") != "off":
            return False
    except (OSError, ValueError):
        return False
    import modules
    return modules.guards_off({folder, *ACCOUNTS.values(), os.environ.get("CLAUDE_CONFIG_DIR") or WORK})


def snapshots():
    """Valid v4 snapshots (live sessions and last known per account), with their write time."""
    cache = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"), "my-herdr")
    out = []
    for p in glob.glob(os.path.join(cache, "cc", "*.json")) + glob.glob(os.path.join(cache, "accounts", "*.json")):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            mtime = os.path.getmtime(p)
        except Exception:
            continue
        if isinstance(d, dict) and d.get("v") == 4:
            t = d.get("t") if num(d.get("t")) else mtime
            out.append((min(t, mtime) if t > time.time() else t, d))
    return out


def pct(d, t, window, now):
    """Usage % of a window (5h/7d) still in force, None if there is none (no data, reset, or too old)."""
    p, r = d.get(f"lim_{window}_pct"), d.get(f"lim_{window}_reset")
    if not num(p):
        return None
    if num(r) and r > 0:
        return int(p) if r > now else None
    return int(p) if now - t < NO_RESET_TTL else None


def usage():
    """{account: [5h, 7d, newest t]} (highest % in force per window) and the same for snapshots
    without an account under the key None."""
    now = time.time()
    per = {}
    for t, d in snapshots():
        a = d.get("account")
        a = a if isinstance(a, str) and a else None
        vals = [pct(d, t, "5h", now), pct(d, t, "7d", now)]
        if vals == [None, None]:
            continue
        u = per.setdefault(a, [None, None, 0])
        for i, v in enumerate(vals):
            if v is not None and (u[i] is None or v > u[i]):
                u[i] = v
        u[2] = max(u[2], t)
    return per


def age(t):
    m = max(0, int((time.time() - t) // 60))
    return f"{m} min ago" if m < 120 else f"{m // 60} h ago"


def show(u):
    if u is None:
        return "no data"
    f = lambda v: "?" if v is None else v
    return f"5h {f(u[0])} % · 7d {f(u[1])} % ({age(u[2])})"


def full(u):
    return (u[0] or 0) >= 90 or (u[1] or 0) >= 100


def account_pick():
    try:
        return preferences.account_pick(preferences.load())
    except (OSError, ValueError) as e:
        sys.exit(f"preferences: {e}")


def pick(argv):
    if len(argv) > 1:
        sys.exit("usage: claude_account.py pick [<account>]")
    wanted = identifier(argv[0]) if argv else None
    per = usage()
    explicit = os.environ.get("MY_HERDR_CLAUDE_CONFIG") or ""
    if explicit:
        name, cfg = account_of(explicit), explicit
        why = "MY_HERDR_CLAUDE_CONFIG" + (f" (wins over --account={shown(wanted)})" if wanted else "")
    elif wanted:
        name, why = wanted, "--account"
        cfg = ACCOUNTS[name] if name != "main" else ""
        if cfg and not os.path.isdir(cfg):
            sys.exit(not_set_up(cfg))
    elif "second" not in ACCOUNTS:
        name, why = "main", "single account"
    elif account_pick() == "main":
        name, why = "main", f"the main account; for the other one, --account={shown('second')}"
    else:
        cands = ["main"]
        note = ""
        if not os.path.isdir(ACCOUNTS["second"]):
            note = f"; {shown('second')} left out: its profile {ACCOUNTS['second']} does not exist"
        elif accepted(ACCOUNTS["second"]):
            cands.append("second")
        else:
            note = (f"; {shown('second')} left out: its profile is not protected by my-herdr's hooks and rules "
                    "(run scripts/link.sh, or scripts/link.ps1 on native Windows, in a terminal)")
        if not any(c in per for c in cands):
            name, why = "main", "no usage data per account: default" + note
        else:
            def key(c):
                u = per.get(c)
                if u is None:
                    return (1, 0, 0, c != "main")
                # A window without a known % is no data for that window: a known account with room wins.
                return (0, full(u), None in u[:2], max(v for v in u[:2] if v is not None), c != "main")
            name = min(cands, key=key)
            why = "by usage: " + ", ".join(f"{shown(c)} {show(per.get(c))}" for c in cands) + note
    if not explicit and not wanted:
        cfg = ACCOUNTS[name] if name != "main" else ""
    u = per.get(name)
    if u is None:
        why += f"; {shown(name)}: no data"
        u = per.get(None)
        if u is not None:
            why += f"; limits from a session with no account: {show(u)}"
    elif "by usage" not in why:
        why += f"; {shown(name)} {show(u)}"
    f = lambda v: "" if v is None else str(v)
    print(f"{shown(name)}\n{cfg}\n{f(u and u[0])}\n{f(u and u[1])}\n{why}")


def trustable(folder):
    """Reason not to trust the folder, or "" if it is the top of a git checkout or worktree and not /,
    ~ or an ancestor of ~."""
    home = os.path.realpath(HOME)
    if folder == os.sep or folder == home or home.startswith(folder.rstrip(os.sep) + os.sep):
        return "/, ~ and the folders above ~ are never trusted"
    try:
        r = subprocess.run(["git", "-C", folder, "rev-parse", "--show-toplevel"], capture_output=True,
                           text=True, encoding="utf-8", timeout=20)       # git writes UTF-8 on every system
        top = os.path.realpath(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else ""
    except Exception:
        top = ""
    return "" if top == folder else "only the top folder of a git checkout or worktree is trusted"


def lock(path):
    """Takes Claude Code's lock on its config (the folder <file>.lock). A stale one (>10 s) is removed
    and retried once. Raises if not acquired in ~5 s."""
    lk = path + ".lock"
    cleared = False
    for _ in range(50):
        try:
            os.mkdir(lk)
            return lk
        except FileExistsError:
            try:
                stale = time.time() - os.path.getmtime(lk) > 10
            except OSError:
                stale = False
            if stale and not cleared:
                cleared = True
                try:
                    os.rmdir(lk)
                except OSError:
                    pass
                continue
            time.sleep(0.1)
    raise RuntimeError(f"{lk} is held (Claude Code is writing it)")


def trust(cfg, folder):
    """Sets projects[<folder>].hasTrustDialogAccepted in the profile's .claude.json, keeping the rest."""
    path = os.path.join(cfg, ".claude.json") if cfg else os.path.join(HOME, ".claude.json")
    folder = os.path.realpath(folder)
    why = trustable(folder)
    if why:
        raise RuntimeError(why)
    if not os.path.isfile(path):
        raise RuntimeError(f"{path} does not exist (has that profile ever been logged in?)")
    real = os.path.realpath(path)   # write through a symlink, never replace it
    lk = lock(path)
    try:
        with open(real, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise RuntimeError(f"{path} is not a JSON object")
        projects = d.setdefault("projects", {})
        if not isinstance(projects, dict):
            raise RuntimeError(f"{path}: projects is not an object")
        entry = projects.get(folder)
        if isinstance(entry, dict) and entry.get("hasTrustDialogAccepted") is True:
            return
        if not isinstance(entry, dict):
            # The fields Claude Code writes for a new project.
            entry = {"allowedTools": [], "mcpContextUris": [], "mcpServers": {}, "enabledMcpjsonServers": [],
                     "disabledMcpjsonServers": []}
            projects[folder] = entry
        entry["hasTrustDialogAccepted"] = True
        mode = os.stat(real).st_mode & 0o777
        fd, tmp = tempfile.mkstemp(prefix=".claude.json.", dir=os.path.dirname(real))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, mode)
            os.replace(tmp, real)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    finally:
        try:
            os.rmdir(lk)
        except OSError:
            pass


def _load(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def tools(cfg, default):
    """{kind: set of names} a profile has: user MCP servers (its .claude.json; the default profile's is
    ~/.claude.json), enabled plugins (settings.json) and skills (skills/, hidden entries left out)."""
    claude_json = os.path.join(HOME, ".claude.json") if default else os.path.join(cfg, ".claude.json")
    mcp = _load(claude_json).get("mcpServers")
    plugins = _load(os.path.join(cfg, "settings.json")).get("enabledPlugins")
    try:
        skills = {n for n in os.listdir(os.path.join(cfg, "skills")) if not n.startswith(".")}
    except OSError:
        skills = set()
    return {"MCP servers": set(mcp) if isinstance(mcp, dict) else set(),
            "plugins": {k for k, v in plugins.items() if v} if isinstance(plugins, dict) else set(),
            "skills": skills}


def diff():
    second = ACCOUNTS.get("second")
    if not second or not os.path.isdir(second) or not os.path.isdir(WORK):
        return
    have = {"main": tools(WORK, True), "second": tools(second, False)}
    lines = []
    for kind in have["main"]:
        for a, b in (("main", "second"), ("second", "main")):
            only = sorted(have[a][kind] - have[b][kind])
            if only:
                lines.append(f"  {kind} only in {shown(a)} ({ACCOUNTS[a]}): {', '.join(only)}")
    if lines:
        print("NOTE: the two Claude profiles do not have the same tools (link.sh and link.ps1 install only my-herdr's "
              "own; add the rest by hand in the profile that lacks it, e.g. my-claude <account> mcp add --scope "
              "user ..., /plugin install ...):\n" + "\n".join(lines))


def main(argv):
    if argv == ["profiles"]:
        print(json.dumps(profiles()))
    elif argv[:1] == ["profiles"] and len(argv) == 2:
        print(ACCOUNTS[identifier(argv[1])])
    elif argv == ["names"]:
        print("|".join(labels().values()))
    elif argv[:1] == ["account"] and len(argv) == 2:
        name = identifier(argv[1])
        print(f"{name}\n{shown(name)}\n{ACCOUNTS[name]}")
    elif argv[:1] == ["menu"] and len(argv) == 3 and argv[2] in ("add", "remove"):
        menu(argv[1], add=argv[2] == "add")
    elif argv[:1] == ["pick"]:
        pick(argv[1:])
    elif argv[:1] == ["guarded"] and len(argv) == 2:
        if not accepted(argv[1]):
            sys.exit(1)
        if not guarded(argv[1]):
            print(f"warning: the guards are off (module.guards=off): an agent of {argv[1]} works without them", file=sys.stderr)
    elif argv == ["diff"]:
        diff()
    elif argv[:1] == ["trust"] and len(argv) == 3:
        try:
            trust(argv[1], argv[2])
        except Exception as e:   # the file is left as it was; the agent gets the trust dialog, as before
            sys.exit(f"warning: {argv[2]} not marked as trusted (the agent may ask): {e}")
    else:
        sys.exit("usage: claude_account.py names | profiles [<account>] | account <account> | pick [<account>] | "
                 "guarded <folder> | diff | menu <file> add|remove | trust <cfg> <folder>")


if __name__ == "__main__":
    if sys.platform == "win32":   # native Windows: UTF-8 and \n to pipes, as on Linux ("·", "‹masked›", read in sh)
        for s in (sys.stdout, sys.stderr):
            s.reconfigure(encoding="utf-8", newline="\n")
    main(sys.argv[1:])

#!/usr/bin/env python3
"""Merges claude/settings.my-herdr.json into the settings.json of each Claude Code profile given (default:
$CLAUDE_CONFIG_DIR or ~/.claude), with the modules the person chose (scripts/modules.py, scripts/preferences.py).

It adds the missing permission rules, hooks and plain settings, never overwriting a value the user set. It drops the
rules listed in "remove", and the my-herdr hooks whose script is in its "hooks" list (retired hooks, at any path or
with any Python) or belongs to a module the person turned off; deny rules stay even then: one of ours and an equal one
of the user's look the same. A my-herdr hook with another path, another Python or an old pre-migration script name is
replaced; it warns about the ones that point to a missing file. Nothing else of the user's is touched, and it saves
settings.json.bak before writing. Safe to repeat: if nothing is missing, it does not write.

It first shows everything it is going to change, and with --dry-run it ends there: nothing is written. What it installs is
written down, with whether it was already there, in ~/.config/my-herdr/installed.json (scripts/installed.py), and from
that, which modules are installed (~/.config/my-herdr/modules).

All the profiles or none. A guard is never lost by accident: each one is tried with the exact command it will have in
the settings (run_guards) and the result is checked (problems) before anything is written; what was written is read and
checked again, and a failure puts every file back. None of that looks at the record. Turning the guards
off (module.guards=off) needs a person who types a code at a terminal; without one they stay, and it says so.

  claude-settings.py [--dry-run] [<profile folder>...]
Exit: 0 ok, 1 nothing was changed, or it says which file to put back by hand."""
import collections, concurrent.futures, contextlib, copy, json, os, re, shlex, shutil, subprocess, sys, tempfile, types

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I does not add it
import installed  # noqa: E402
import modules  # noqa: E402
import preferences  # noqa: E402
from modules import command_script, hooks_of, script_name, script_of, script_path  # noqa: E402

REPO = modules.REPO.replace("\\", "/")
# Top-level keys of settings.my-herdr.json merged one by one; any other key is a plain Claude Code setting.
MERGED = {"_comment", "permissions", "remove", "retired", "hooks", "statusLine"}


def ours():
    """claude/settings.my-herdr.json with this checkout's path and this computer's Python in the commands."""
    with open(os.path.join(modules.REPO, "claude", "settings.my-herdr.json"), encoding="utf-8") as f:
        got = json.load(f)
    for part in ("hooks", "statusLine"):
        got[part] = json.loads(json.dumps(got[part]).replace("{{REPO}}", REPO))
    # MY_HERDR_PYTHON (set by link.ps1): the real Python (python3 is often the fake Microsoft Store launcher), with
    # -X utf8 (-I ignores PYTHONUTF8; without it, hook output with emoji or non-Latin-1 text dies on cp1252).
    py = os.environ.get("MY_HERDR_PYTHON", "").replace("\\", "/")
    if py:
        for h in [h for groups in got["hooks"].values() for g in groups for h in g["hooks"]] + [got["statusLine"]]:
            if h["command"].startswith("python3 "):
                h["command"] = f'"{py}" -X utf8 ' + h["command"][len("python3 "):]
    return got


def key(h):
    """Identity of a hook: the script it calls (whatever the path, the Python or an old name); else the whole hook."""
    return command_script(h) or json.dumps(h, sort_keys=True)


def plan(current, ours, rows, states, keep=()):
    """(new settings, how many changes): current with what the modules that are on install, without what the ones that
    are off had. Writes nothing and leaves current as it is. states: {module: on|off|-} (modules.chosen). keep: {(list, rule)} of
    "remove" that the person had before us."""
    new, changes = copy.deepcopy(current), 0
    owner = {r.name: modules.state(r, states) for r in rows if r.kind == "hook"}
    for kind, rules in ours["permissions"].items():
        if kind == "deny" and not deny_on(rows, states):
            continue
        lst = new.setdefault("permissions", {}).setdefault(kind, [])
        for r in rules:
            if r not in lst:
                lst.append(r); changes += 1
    # Rules my-herdr added before and no longer wants (e.g. the merge/push `ask` rules, now decided by a hook):
    # removed only on an exact match; the same rule added by hand by the user, after us, would go too.
    perms = new.get("permissions", {})
    for kind, rules in ours["remove"].items():
        if kind == "hooks":   # retired hook scripts: below, after the merge
            continue
        lst = perms.get(kind, [])
        for r in rules:
            while r in lst and (kind, r) not in keep:
                lst.remove(r); changes += 1
        if kind in perms and not lst:
            del perms[kind]
    # Hooks: per event, each hook of ours REPLACES the one that already calls the same script (even if it points to
    # another path of the repo, another Python or an old script name) and old duplicates are removed; if it was not
    # there, it is added. Hooks that are not my-herdr's (another script) are never touched.
    hooks = new.setdefault("hooks", {})
    for event, groups in ours["hooks"].items():
        lst = hooks.setdefault(event, [])
        for g in groups:
            missing = []
            for h in g["hooks"]:
                k, placed = key(h), False
                if owner[k] != "on":
                    continue
                for grp in list(lst):
                    before, kept = grp.get("hooks", []), []
                    for e in before:
                        if key(e) != k:
                            kept.append(e)
                        elif not placed and grp.get("matcher") == g.get("matcher"):
                            kept.append(h); placed = True
                            if e != h:
                                changes += 1
                        else:   # a duplicate, or the same hook under another matcher: an old copy
                            changes += 1
                    grp["hooks"] = kept
                    if before and not kept:
                        lst.remove(grp)
                if not placed:
                    missing.append(h)
            if missing:
                lst.append({**g, "hooks": missing}); changes += 1
    # Retired hooks (remove.hooks: script names) and those of a module that is off: dropped from every event, whatever
    # their path or Python; groups and events left empty go too. A hook of the user's own (another script) stays.
    gone = removable(ours, rows, states)
    for event in list(hooks):
        for grp in list(hooks[event]):
            before = grp.get("hooks", [])
            kept = [h for h in before if command_script(h) not in gone]
            if len(kept) != len(before):
                changes += len(before) - len(kept)
                grp["hooks"] = kept
                if not kept:
                    hooks[event].remove(grp)
        if not hooks[event]:
            del hooks[event]
    # Status line: installed if there is none, and UPDATED if the current one is ours
    # (another path of the repo or another Python); a status line of the user's own is never touched.
    if new.get("statusLine") is None or (our_status_line(new["statusLine"]) and new["statusLine"] != ours["statusLine"]):
        new["statusLine"] = copy.deepcopy(ours["statusLine"]); changes += 1
    # Plain settings: set only if missing. A value the user already chose, even the opposite one, is never overwritten.
    for k, v in ours.items():
        if k not in MERGED and k not in new:
            new[k] = v; changes += 1
    return new, changes


def our_status_line(line):
    return "/claude/statusline.py" in str(line.get("command", "")) if isinstance(line, dict) else False


def deny_on(rows, states):
    return any(r.kind == "deny" and modules.state(r, states) == "on" for r in rows)


def removable(ours, rows, states):
    """The hook scripts that may go: retired, or of a module the person turned off."""
    return set(ours["remove"]["hooks"]) | {r.name for r in rows if r.kind == "hook" and modules.state(r, states) == "off"}


def missing_guards(before, after, ours, rows, states):
    """Check 3: with the guards on, each one is there (event, matcher, command) and so is every deny rule of ours.
    Always: every deny rule that was there."""
    guards, there, out = modules.hook_names(rows, "guards"), hooks_of(after), []
    for event, matcher, h in hooks_of(ours):
        name = command_script(h)
        if name in guards and states["guards"] == "on" and (event, matcher, h) not in there:
            out.append(f"the guard {name} is missing ({event}, {matcher})")
    want = before.get("permissions", {}).get("deny", []) + (ours["permissions"]["deny"] if deny_on(rows, states) else [])
    got = after.get("permissions", {}).get("deny", [])
    return out + [f"the deny rule {r} is missing" for r in dict.fromkeys(want) if r not in got]


def lost(before, after, ours, rows, states):
    """Check 4: what goes is ours, and retired or of a module that is off."""
    known, may_go = modules.hook_names(rows) | set(ours["remove"]["hooks"]), removable(ours, rows, states)
    there, out = hooks_of(after), []
    names = {(event, command_script(h)) for event, _, h in there}
    for event, matcher, h in hooks_of(before):
        name = command_script(h)
        if name in known:
            if (event, name) not in names and name not in may_go:
                out.append(f"the {event} hook {name} would go")
        elif (event, matcher, h) not in there:
            out.append(f"the user's {event} hook {h.get('command')} would go")
    perms, now = before.get("permissions", {}), after.get("permissions", {})
    for kind, rules in perms.items():
        if kind == "deny":      # check 3
            continue
        same = all(r in now.get(kind, []) or r in ours["remove"].get(kind, []) for r in rules) if isinstance(rules, list) \
            else now.get(kind) == rules
        if not same:
            out.append(f"permissions.{kind} would change")
    for k, v in before.items():
        if k not in ("hooks", "permissions") and after.get(k) != v and not (k == "statusLine" and (v is None or our_status_line(v))):
            out.append(f"{k} would change")
    return out


def problems(before, after, ours, rows, states):
    return missing_guards(before, after, ours, rows, states) + lost(before, after, ours, rows, states)


def warnings(settings, ours):
    """My-herdr hooks that point to a missing file (a broken hook blocks the tool, exit code 2, or leaves it unguarded,
    and nobody notices), and a status line that is not ours."""
    mine = {command_script(h) for _, _, h in hooks_of(ours)}
    for event, _, h in hooks_of(settings):
        s = script_of(h.get("command"))
        if s and script_name(s[0]) in mine and not os.path.exists(os.path.expanduser(s[1])):
            yield f"the my-herdr {event} hook points to {script_path(s) or s[0]}, which does not exist; run scripts/link.sh from the current repo"
    if settings.get("statusLine") != ours["statusLine"]:
        yield "you already have your own status line; leaving it alone (my-herdr's: claude/statusline.py)"


# ---------- The record and the preview ----------

def was_here(settings, ours, rows):
    """Whether a my-herdr has been in these settings: they have a hook of it, or its status line."""
    return bool(modules.scripts_in(settings) & {*modules.hook_names(rows), *ours["remove"]["hooks"]}) or our_status_line(settings.get("statusLine"))


def told(loaded):
    """Whether this computer can tell what was there before my-herdr: it has a record, or no my-herdr was ever installed."""
    return loaded[0] == "fine" or loaded[0] == "missing" and not os.path.exists(modules.installed_path())


def units_of(record, file, before, after, ours, rows, states):
    """The units (scripts/installed.py) of this settings file once it has `after`; before: None if there is no file yet."""
    had = {installed.identity(u): u for u in record["units"] if u["kind"] in installed.IDENTITY
           and os.path.normcase(installed.where(u)) == os.path.normcase(file)}
    out, old, module = {}, before or {}, {r.name: "+".join(r.modules) for r in rows if r.kind in ("hook", "deny")}
    # A my-herdr that wrote no record was here: a rule equal to ours may be ours or the person's.
    from_before = not had and was_here(old, ours, rows)
    # The record has hooks of this file and none is there: it is another file by now, or a run was cut short before
    # writing it. What it said of a rule or a setting no longer holds.
    hooks = [u for u in had.values() if u["kind"] == "hook"]
    replaced = bool(hooks) and all(installed.current(u, old) is None for u in hooks)

    def add(origin, kind, module="core", **what):
        unit = {"kind": kind, "file": file, **what, "module": module, "checkout": REPO, "origin": origin}
        out.setdefault(installed.identity(unit), unit)

    def add_plain(there, kind, module="core", **what):
        """A rule or a setting: nothing in it says whose it is."""
        known = had.get(installed.identity({"kind": kind, "file": file, **what}))
        origin = "unknown" if replaced and known and known["origin"] == "ours" else known["origin"] if known else None
        add("ours" if not there else origin or ("unknown" if from_before else "there"), kind, module, **what)
    if before is None or installed.identity({"kind": "file", "file": file}) in had:     # the last one that installs owns it
        add("ours", "file")
    now = hooks_of(after)
    for event, matcher, h in hooks_of(ours):
        if (event, matcher, h) in now:
            add("ours", "hook", module[command_script(h)], event=event, matcher=matcher, script=command_script(h), command=h["command"])
    if after.get("statusLine") == ours["statusLine"]:
        add("ours", "setting", key="statusLine", value=ours["statusLine"])
    for kind, rules in ours["permissions"].items():
        for r in rules if kind != "deny" or deny_on(rows, states) else []:
            if r in after["permissions"][kind]:
                add_plain(r in old.get("permissions", {}).get(kind, []), "rule", module["*"] if kind == "deny" else "core", list=kind, rule=r)
    for kind, rules in ours["remove"].items():      # one that is left is the person's (plan, keep)
        for r in rules if kind != "hooks" else []:
            if r in after.get("permissions", {}).get(kind, []):
                add("there", "rule", list=kind, rule=r)
    for k, v in ours.items():
        if k not in MERGED and after.get(k) == v:
            add_plain(k in old, "setting", key=k, value=v)
    # What is there and this checkout does not want (now): what was known of it stays.
    for known, unit in had.items():
        if installed.current(unit, after) is not None:
            stale = replaced and unit["kind"] in ("rule", "setting") and unit["origin"] == "ours"
            out.setdefault(known, {**unit, "origin": "unknown"} if stale else unit)
    # A hook that runs this checkout's script, but not as we write it: what else it says may be the person's.
    for event, matcher, h in now if from_before else []:
        if command_script(h) in module and installed.points(h["command"], REPO):
            add("unknown", "hook", module[command_script(h)], event=event, matcher=matcher, script=command_script(h))
    return list(out.values())


def turned_off(rules):
    """What new deny rules mean, for the preview: the commands no agent can run, by name, and how many are about files."""
    commands = [re.sub(r"^Bash\((.*?)\*?\)$", r"\1", r) for r in rules if not re.match(r"(Read|Edit)\(|Bash\(cat ", r)]
    files = len(rules) - len(commands)
    return ([f"    turned off for agents, in every project: {', '.join(commands)}"] if commands else []) + (
        [f"    {files} of the deny rules: files that usually hold passwords and keys"] if files else [])


def changes_in(before, after):
    """The lines of the preview: what is new, counted; what is replaced or goes, one by one. And how many of each."""
    def things(settings):
        out = collections.Counter(("hook", event, matcher, json.dumps(h, sort_keys=True)) for event, matcher, h in hooks_of(settings))
        out.update(("rule", kind, r, "") for kind, rules in settings.get("permissions", {}).items() if isinstance(rules, list) for r in rules)
        out.update(("setting", k, "", json.dumps(v, sort_keys=True)) for k, v in settings.items() if k not in ("hooks", "permissions"))
        return out

    def name(kind, where, what, value):
        """How it is shown: never a command or a value, which may be the person's."""
        if kind == "hook":
            return f"{where} hook {command_script(json.loads(value))}"
        return f"{where} rule {what}" if kind == "rule" else where

    was, now = things(before), things(after)
    gone, come = ([(t, name(*t)) for t in x.elements()] for x in (was - now, now - was))
    new, lines = collections.Counter(), []
    for t, shown in come:
        old = next((x for x in gone if x[1] == shown), None)
        if old:
            gone.remove(old)
            where = script_of(json.loads(old[0][3]).get("command")) if t[0] == "hook" else None
            where = script_path(where) if where else None
            lines.append(f"  ~ {shown}" + (f" (it ran {where})" if where else ""))
        else:
            new["hook" if t[0] == "hook" else f"{t[1]} rule" if t[0] == "rule" else shown] += 1
    counts = {"added": sum(new.values()), "replaced": len(lines), "removed": len(gone)}
    lines += [f"  - {shown}" for _, shown in gone]
    lines += turned_off([t[2] for t, _ in come if t[:2] == ("rule", "deny")])
    return ["+ " + ", ".join(what if what in after else f"{n} {what}" + "s" * (n > 1) for what, n in new.items())] * bool(new), lines, counts


# ---------- Check 5: the guards run ----------

def calls(folder):
    """{guard: a made-up call it must deny or ask about}. folder: a git repo where another agent works, too."""
    def bash(command):
        return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": folder}
    return {"secrets_guard.py": {"tool_name": "Read", "tool_input": {"file_path": folder + "/.env"}, "cwd": folder},
            "publish_gate.py": bash("git push --force origin main"),
            "remote_gate.py": bash("hc exec --on made-up-machine ls"),
            "shared_checkout.py": bash("git switch made-up-branch")}


def run_guards(commands):
    """[why a guard does not work]. commands: {(guard, command as written in the settings)}. In a temporary home: no
    grant of the person's answers for a guard, and nothing reaches the real decision log."""
    if not commands:
        return []
    tmp = tempfile.mkdtemp(prefix="my-herdr-guards-")
    try:
        repo, programs = os.path.join(tmp, "repo").replace("\\", "/"), os.path.join(tmp, "bin")
        os.makedirs(repo)
        os.makedirs(programs)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("MY_HERDR_", "HC_", "XDG_", "GIT_", "CLAUDE"))}
        modules.version_managers(env, tmp)
        env.update(HOME=tmp, USERPROFILE=tmp, HERDR_APP_HOME=tmp, MY_HERDR_NO_DECISION_LOG="1", HC_TERMINAL_ID="t1",
                   PATH=programs + os.pathsep + env.get("PATH", ""))
        # shared_checkout.py asks hc who else is there. Windows only starts an .exe by that name: no answer there, and
        # that guard lets the call through; what is checked is that it runs.
        fake_hc = os.name != "nt" and _fake_hc(programs, repo, env)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            got = pool.map(lambda c: _run_guard(*c, calls(repo), repo, env, fake_hc), sorted(commands))
            return [why for why in got if why]
    finally:    # a program of a guard may still hold it: what is left there is no reason to stop. Not
        # TemporaryDirectory(ignore_cleanup_errors=True): new in 3.10, where it recurses without end on Windows
        shutil.rmtree(tmp, ignore_errors=True)


def _fake_hc(programs, repo, env):
    """Whether shared_checkout.py can ask it who else is there. Not where nothing can be run (a noexec /tmp)."""
    other = {"address": "t2", "state": "live", "status": "idle", "agent": "claude-code", "cwd": repo}
    path = os.path.join(programs, "hc")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"#!/bin/sh\ncase \"$1\" in ls) echo {shlex.quote(json.dumps({'terminals': [other]}))} ;; "
                f"get) echo {shlex.quote(json.dumps(other))} ;; *) exit 1 ;; esac\n")
    os.chmod(path, 0o755)
    try:
        for argv in (["git", "init", "-q", repo], [path, "ls"]):
            subprocess.run(argv, env=env, check=True, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _run_guard(name, command, calls, repo, env, fake_hc):
    if name not in calls:
        return f"{name}: no made-up call to try it with (scripts/claude-settings.py, calls)"
    shell = shutil.which("sh")      # as Claude Code runs it; Git Bash's on native Windows
    why = ""
    for _ in range(2):      # a computer under load may be slow once
        try:
            r = subprocess.run([shell, "-c", command] if shell else command, shell=not shell, env=env, cwd=repo, timeout=60,
                               input=json.dumps(calls[name]).encode(), capture_output=True)
        except (OSError, subprocess.TimeoutExpired) as e:
            why = f"{name}: it did not finish: {e}\n    its command: {command}"
            continue
        out, err = (x.decode("utf-8", "replace").strip() for x in (r.stdout, r.stderr))
        try:
            answer = json.loads(out)["hookSpecificOutput"]["permissionDecision"]
        except (ValueError, KeyError, TypeError):
            answer = None
        if answer in ("deny", "ask"):
            return ""
        if name == "shared_checkout.py" and not fake_hc and (r.returncode, out, err) == (0, "", ""):
            return ""
        what, cause = (f"it did not run (exit {r.returncode})", "that Python does not start outside your home folder (a shim of a "
                       "version manager?); run the installer with MY_HERDR_PYTHON=<path of a real python3>") if r.returncode else \
                      ("it let a made-up call through", "the script of the guard is not the one of this version")
        why = f"{name}: {what}: {(err or out)[-300:]}\n    its command: {command}\n    likely cause: {cause}"
    return why


# ---------- Writing ----------

def path_of(folder):
    return os.path.join(folder, "settings.json")


def original(path):
    """What a file has, to put it back; None only if there is none. Any other failure to read it is raised."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def other_profiles(folders):
    """The profiles of this computer that are not in this run (~/.claude, the second account's): (the ones that share a
    settings file with it through a link, the rest)."""
    r = subprocess.run([sys.executable, "-I", os.path.join(modules.HERE, "claude_account.py"), "profiles"], capture_output=True,
                       timeout=60, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise ValueError(f"cannot tell which profiles there are: {r.stderr.decode('utf-8', 'replace').strip()}")
    known = json.loads(r.stdout.decode("utf-8", "replace"))
    here, files = {os.path.normcase(os.path.abspath(f)) for f in folders}, {os.path.realpath(path_of(f)) for f in folders}
    others = [f for f in (known["main"], known["second"]) if f and os.path.normcase(os.path.abspath(f)) not in here]
    sharing = [f for f in others if os.path.realpath(path_of(f)) in files]
    return sharing, [f for f in others if f not in sharing]


def without_guards(folders, rows, dry):
    """The person asked for module.guards=off: True once it is confirmed (now, or before: the state of the profiles
    says it), False if there is nobody to ask. ValueError if the person does not confirm. dry: nothing will be written,
    so the person who could confirm it is not asked."""
    if modules.guards_off(folders, rows):
        return True
    if dry and modules.at_terminal():
        print("turning the guards off asks for a code first")
        return True
    guards = modules.hook_names(rows, "guards")
    there = {f: modules.scripts_in(modules.read_settings(f)) & guards for f in folders}
    answer = modules.confirm_guards_off([f"{f}: {', '.join(sorted(there[f] or guards))}" + ("" if there[f] else " (not installed yet)")
                                         for f in folders])
    if answer is False:
        raise ValueError("the guards were not turned off")
    if answer is None:
        print("WARNING: module.guards=off needs a person at a terminal: the guards stay. Run the installer yourself "
              "(scripts/link.sh, or scripts/link.ps1 on native Windows), not from an agent.")
    return bool(answer)


def load_record():
    got = installed.load()
    if got[0] == "newer":
        raise ValueError(f"{installed.path()} was written by a newer my-herdr: update this checkout ({REPO})")
    installed.refuse_lost(got[1])
    return got


def install(folders, dry=False):
    refusal = modules.worktree_refusal([*folders, preferences.config_dir()])
    if refusal:
        raise ValueError(refusal)
    with contextlib.nullcontext() if dry else installed.lock():     # a preview writes nothing, not even the lock
        install_locked(folders, dry)


def decide(folders, dry):
    """What takes a while or asks the person, before the list is made: which modules, and that the guards work."""
    bad = modules.problems()
    if bad:
        raise ValueError("the manifest and the repo disagree:\n  " + "\n  ".join(bad))
    rows, source, states = modules.load(), ours(), modules.chosen(preferences.load())
    load_record()
    for f in folders:
        modules.read_settings(f)    # one that cannot be read stops all, before any question
    guards, sharing, keep = modules.hook_names(rows, "guards"), [], []
    if states["guards"] == "off":
        sharing, apart = other_profiles(folders)
        if not without_guards([*folders, *sharing], rows, dry):
            states["guards"] = "on"
    if states["guards"] == "off":
        keep = [f for f in apart if modules.scripts_in(modules.read_settings(f)) & guards]
    else:
        bad = run_guards({(command_script(h), h["command"]) for _, _, h in hooks_of(source) if command_script(h) in guards})
        if bad:
            raise ValueError("a guard does not work with the command of the settings:\n  " + "\n  ".join(bad))
    return types.SimpleNamespace(rows=rows, source=source, states=states, sharing=sharing, keep=keep)


def planned(folders, loaded, chosen):
    """The part of the list that is about these profiles: its units, by file (files), and its operations. Read now, after
    decide(): the settings may have changed meanwhile."""
    rows, source, states, had = chosen.rows, chosen.source, chosen.states, installed.known(loaded[1])
    todo, files, others, ops = [], {}, [], []
    for f in folders:
        path, real = path_of(f), os.path.realpath(path_of(f))
        data, before = original(path), modules.read_settings(f)
        try:
            fresh = told(loaded) and not was_here(before, source, rows)     # nothing in it is ours, nor in its .bak
            keep = {(u["list"], u["rule"]) for u in had.values() if u["kind"] == "rule" and u["origin"] == "there" and u["file"] == real}
            keep |= {(kind, r) for kind, rules in source["remove"].items() for r in rules} if fresh else set()
            after, changes = plan(before, source, rows, states, keep)
            bad = problems(before, after, source, rows, states)
            units = [] if bad else units_of(loaded[1], real, None if data is None else before, after, source, rows, states)
            new, lines, counts = changes_in(before, after)
        except (AttributeError, TypeError, KeyError) as e:
            raise ValueError(f"{path} has a shape this does not know ({e!r}); leaving it alone")
        if bad:
            raise ValueError(f"{path}: " + "; ".join(bad))
        todo.append((f, before, after, counts if changes else None))
        if real not in files:       # two profiles may share one through a link: written, and written down, once
            files[real] = units
            made, making = installed.add_folders(had, f, checkout=REPO)
            copied = "" if data is None else f" (what it had is kept in {installed.shown(path)}.bak)"
            write = installed.Write(path, data, installed.as_json(after), [f"{installed.shown(path)}: " + "".join(new) + copied, *lines],
                                    copy=True) if changes else None
            copy_unit, aside = installed.copy_of(had, path, write, fresh, checkout=REPO)
            others += [*made, *[copy_unit] * bool(copy_unit)]
            ops += [*making, *aside, *[write] * bool(write)]
    return types.SimpleNamespace(todo=todo, places=list(files), units=[u for us in files.values() for u in us] + others, ops=ops,
                                 # One file for the whole computer: the guards are off only if no profile has one.
                                 states={**states, "guards": "on"} if chosen.keep else states)


def whole(loaded, places, units, states, ops, names):
    """The whole list: these operations, with the record and the file of the modules around them. places: the files, links
    and folders whose units are these ones now. names: as in installed.updated."""
    folders, making = installed.add_folders(installed.known(loaded[1]), preferences.config_dir(), checkout=REPO)
    units = list({installed.identity(u): u for u in units + folders}.values())      # two folders may need the same one
    making = list({op.path: op for op in [*making, *(op for op in ops if isinstance(op, installed.Folder))]}.values())
    ops = [op for op in ops if not isinstance(op, installed.Folder)]
    record = installed.updated(loaded[1], places, units, states, REPO, preferences._git(REPO, "rev-parse", "HEAD"), names)
    first, last = installed.save(loaded, record)
    path, text = modules.installed_path(), modules.installed_text(record["modules"]).encode()
    there = installed.read(path)
    modules_file = [] if there == text else [installed.Write(path, there, text, [f"{installed.shown(path)}: which modules are installed"],
                                                             how=lambda: modules.write_installed(record["modules"]))]
    return [*first, *making, *ops, *modules_file, *last]


def once_written(part, chosen):
    """The check of what was written; a failure puts every file back."""
    for f, before, _, _ in part.todo:
        bad = missing_guards(before, modules.read_settings(f), chosen.source, chosen.rows, chosen.states)
        if bad:
            raise ValueError(f"{path_of(f)}, once written: " + "; ".join(bad))


def install_locked(folders, dry):
    chosen = decide(folders, dry)
    loaded = load_record()
    part = planned(folders, loaded, chosen)
    ops = whole(loaded, part.places, part.units, part.states, part.ops, map(path_of, folders))
    installed.refuse_blocked(ops)
    installed.show(ops)
    if dry:
        return
    try:
        installed.run(ops, lambda: once_written(part, chosen))
    except installed.NotRestored:
        raise
    except BaseException:
        if ops:
            print("the settings of every profile are as they were", file=sys.stderr)
        raise
    report(part, chosen)


def report(part, chosen):
    """What the person is told about the profiles once it is done."""
    for f, _, after, counts in part.todo:
        for w in warnings(after, chosen.source):
            print(f"warning: {w}")
        if counts:
            print(f"updated: {path_of(f)} (my-herdr rules, hooks and settings: "
                  + ", ".join(f"{n} {what}" for what, n in counts.items() if n) + ")")
    if chosen.states["guards"] == "off":
        print("the guards are off in " + (", ".join([*(f for f, *_ in part.todo), *chosen.sharing]) if chosen.keep else "every profile")
              + "".join(f"; {f} keeps them" for f in chosen.keep)
              + "; the deny rules stay (an equal rule of yours looks the same)")


def main(argv):
    folders, options = {}, {a for a in argv if a.startswith("--")}
    for f in [a for a in argv if a not in options] or [os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")]:
        folders.setdefault(os.path.normcase(os.path.realpath(f)), f)
    try:
        if options - {"--dry-run"}:
            raise ValueError(f"unknown option: {', '.join(sorted(options - {'--dry-run'}))}")
        install(list(folders.values()), dry=bool(options))
    except installed.NotRestored as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(f"ERROR: {e}\nmy-herdr: nothing was changed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":   # native Windows: UTF-8 to pipes, as on Linux
        for s in (sys.stdout, sys.stderr):
            s.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))

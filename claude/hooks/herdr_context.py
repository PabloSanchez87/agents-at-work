#!/usr/bin/env python3
"""SessionStart hook (my-herdr): if the session runs inside herdr, give the agent the facts it would
otherwise have to find out (terminal, space, tab, layout, live children, fric machine). Silent outside
herdr, and in a Claude Code session started by another one (a `claude -p` from an agent's Bash inherits its
HC_TERMINAL_ID: hc_common.nested), which must not take that session's identity. Facts only, no instructions (those live in the herdr skill). Fast: a few seconds at most.

It also starts the agent log (scripts/agent_log.py) if it is not running, and gives the retro notice
only to the main session (not to children), as a fact and at most once a day."""
import datetime as dt, json, os, re, subprocess, sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
sys.path.insert(0, os.path.join(REPO, "scripts"))   # my_name, retro
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # shared_checkout (-I leaves this folder out)
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "my-herdr")
SHELLS = {"zsh", "bash", "sh", "dash", "fish", "pwsh", "powershell", "cmd"}

# The open window (Windows in WSL mode or Linux): the repo's scripts/herdr-window.
WINDOW = os.path.join(REPO, "scripts", "herdr-window")
if os.name == "nt":  # native Windows: herdr-window is an sh script; talk to the app directly
    import shutil
    WINDOW = shutil.which("herdr-app") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "herdr-app", "herdr-app.exe")

def run(*cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=4,
                           stdin=subprocess.DEVNULL)   # utf-8: hc's JSON carries titles and Windows paths
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""

def unpushed_fric_notes(repo=REPO):
    """Unpushed fric commits: fric commits them on the default branch (origin/HEAD's, else main or master)
    whatever branch is checked out, so they are counted there (origin/<default>..<default>)."""
    b = run("git", "-C", repo, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD").strip().split("/", 1)[-1]
    if not b:
        b = next((x for x in ("main", "master") if run("git", "-C", repo, "rev-parse", "-q", "--verify", "refs/heads/" + x)), "")
    if not b:
        return 0
    # --cherry-pick: a note that fric's push retry already rebuilt on top of origin is not pending.
    out = run("git", "-C", repo, "log", "--format=%s", "--cherry-pick", "--right-only", f"origin/{b}...{b}")
    return sum(1 for x in out.splitlines() if x.startswith("fric("))

def feedback_here():
    """preferences.Feedback of this computer: where fric's notes go."""
    import preferences
    return preferences.here()


def fric_machine_line(mach, fb):
    """Which computer this is, for the texts that say so, and what fric does with its notes."""
    does = {"auto": "pushes on its own", "ask": "private: fric asks before pushing; no work data in notes or names",
            "off": "its notes stay on this computer"}[fb.push]
    return f"fric machine: `{mach}` ({does})."


def fric_notes_line(private, pend):
    """The start-up line about unpushed fric notes. On a public machine they should have gone out on
    their own: the automatic push failed (remote ahead, no network; ~/.cache/my-herdr/fric.log)."""
    if not pend:
        return ""
    if private:
        return (f"There are {pend} unpushed fric note(s): ask the user whether to review and push them with "
                "`fric --review` (from their terminal; you cannot).")
    return (f"There are {pend} fric note(s) that did not push on their own (see ~/.cache/my-herdr/fric.log): "
            "tell the user: `git pull` on the default branch, then `git push` (or the next fric pushes them).")

def agent_log_command():
    """argv to start the agent log in its own terminal (with the real Python if MY_HERDR_PYTHON is set)."""
    py = os.environ.get("MY_HERDR_PYTHON") or sys.executable or "python3"
    return ["hc", "run", "--bg", "--keep", "--no-parent", "--name", "agent-log", "--",
            py, "-I", os.path.join(REPO, "scripts", "agent_log.py")]


def agent_log_todo(ls, get=None):
    """What to do with the agent log: "" if it runs, "start" if none is alive, "restart" if the
    "agent-log" terminal is alive but only with a shell (what is left after a restart without OSC 7577).
    get(address) -> dict from `hc get`, to see which program runs."""
    b = next((x for x in ls if x.get("name") == "agent-log" and x.get("state") == "live"), None)
    if not b:
        return "start"
    fg = ((get(b.get("address")) if get else None) or {}).get("foreground") or {}
    # On Windows hc names the program with its extension ("pwsh.exe"): compare without it.
    name = (fg.get("name") or "").lower()
    if name.endswith(".exe"):
        name = name[:-4]
    if name in SHELLS and not any("agent_log" in str(a) for a in fg.get("argv") or []):
        return "restart"
    return ""


def ensure_agent_log(ls):
    if os.environ.get("MY_HERDR_NO_AGENT_LOG"):
        return
    def get(addr):
        try:
            return json.loads(run("hc", "get", addr) or "{}")
        except ValueError:
            return {}
    todo = agent_log_todo(ls, get)
    if todo == "restart":
        run("hc", "kill", "agent-log")
    if todo:
        run(*agent_log_command())


def retro_notice_today(is_child, notice, today=None, marker=None):
    """The retro notice, only to the main session and once a day ("" if not due)."""
    if is_child or not notice:
        return ""
    today = today or dt.date.today().isoformat()
    marker = marker or os.path.join(CACHE, "retro-notice")
    try:
        with open(marker, encoding="utf-8") as f:
            if f.read().strip() == today:
                return ""
    except OSError:
        pass
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w", encoding="utf-8") as f:
            f.write(today)
    except OSError:
        pass
    return notice


def grandchildren_summary(ls, t, children):
    """Live grandchildren (children of my children): "N live grandchildren (2 of h1, 1 of h2)" or "" if none."""
    per = {}
    for h in children:
        n = sum(1 for x in ls if x.get("parent") == h["address"] and x.get("state") == "live")
        if n:
            per[h.get("name") or h["address"]] = n
    if not per:
        return ""
    total = sum(per.values())
    return f"{total} live grandchild{'ren' if total != 1 else ''} (" + ", ".join(f"{n} of {q}" for q, n in per.items()) + ")"


def linked_key_line(machines_json):
    """The start-up line when a linked machine is unreachable because its ssh key is not loaded (a key with a
    passphrase, after a reboot of this machine: docs/guide/two-computers.md), or ""."""
    try:
        ms = json.loads(machines_json or "{}").get("machines") or []
    except (ValueError, AttributeError):
        return ""
    names = [m.get("name") for m in ms if isinstance(m, dict) and m.get("state") != "connected"
             and "Permission denied (publickey" in str(m.get("why") or "") and m.get("name")]
    if not names:
        return ""
    return (f"Linked machine {', '.join(f'`{n}`' for n in names)} unreachable: its ssh key is not loaded. Tell the user to "
            "open a new terminal if their shell loads the key (it asks the passphrase), or run `ssh-add <key>`; hc reconnects by itself.")

WSL_INTEROP = "/proc/sys/fs/binfmt_misc/WSLInterop"
WSL_CONF = "/etc/wsl.conf"

def windows_path_line(path, interop=None, ssh="", wslconf=WSL_CONF):
    """The start-up line when this WSL session has no Windows PATH, or "". It happens when ssh started the herdr
    core (the other machine connected before the window opened): the core and its terminals keep
    the ssh session's environment. path: $PATH; interop: whether Windows programs can run here (default: WSL's
    binfmt entry exists); ssh: $SSH_CONNECTION, which the session inherits from a core started by ssh;
    wslconf: WSL's settings, where appendWindowsPath=false means no Windows PATH on purpose (silent then)."""
    if interop is None:
        interop = os.path.exists(WSL_INTEROP)
    if not interop or any(re.match(r"/mnt/[a-z]/", p) for p in (path or "").split(":")):
        return ""
    try:
        with open(wslconf, encoding="utf-8", errors="replace") as f:
            if re.search(r"^\s*appendWindowsPath\s*=\s*false\b", f.read(), re.I | re.M):
                return ""
    except OSError:
        pass
    cause = "the herdr core was started by ssh, before the window" if ssh else "the herdr core started without it"
    return (f"No Windows PATH in this WSL session ({cause}): no powershell.exe for scripts and tools (herdr-window works around it). "
            "Tell the user to run `hc server restart --fresh` in a WSL terminal outside herdr (running programs keep "
            "going; new terminals get the fix); the `~/.zshenv` block in docs/guide/two-computers.md prevents it.")

# The rules that failed most, for main sessions only: children get their own line. Keep them short:
# the context is cut at 2000 characters.
SPAWN_RULE = (
    "Agents the user may want to watch (reviews, long or parallel work): launch them with `spawn-child`, never with "
    "the internal Agent tool (hidden in herdr). Internal subagents only for short lookups only you need.")
LABEL_RULE = "Start every `hc send` with your label."


def version_line(status):
    """The start-up line for `my-version --status` output (one change per line); "" when there is none."""
    change = "; ".join(x.strip() for x in (status or "").splitlines() if x.strip())
    if not change:
        return ""
    return f"herdr: {change}. Load the `my-version` skill: before the user restarts into an available version, `my-version --pending` on both machines; after installing, `my-version` (reference, checks, workarounds)."


def identity_line(me, parent, machine):
    """The session's visible label (scripts/my_name.py: "<machine> · <name>", a child's "← <parent>"), first in
    the context so it survives the 2000-character cut. parent: the parent's `hc get` object, or None."""
    import my_name
    name = my_name.resolve(me)
    pname = my_name.resolve(parent) if parent else (f"({me['parent']})" if me.get("parent") else None)
    tail = " Name sessions to the user by their label (`my-name --show <t>`), never a bare address."
    own = (me.get("labels") or {}).get(my_name.LABEL) or me.get("name")
    if not own and not me.get("parent"):
        return (f"You are `{my_name.visible(machine, name)}` ({me.get('address')}). No name of your own yet: once you "
                "know your task, run `my-name <name>` (short, a-z 0-9 -)." + tail)
    return f"You are `{my_name.visible(machine, name, pname)}` ({me.get('address')})." + tail


def main():
    import hc_common
    from preferences import installed
    t = hc_common.own_terminal()   # None in a nested `claude -p`: the terminal is the outer session's
    if not t:
        return 0
    lines = [f"This session runs inside herdr (terminal {t}). Before tabs, panes, agents or showing files, load the `herdr` skill."]
    try:
        me = json.loads(run("hc", "get", t) or "{}")
    except ValueError:
        me = {}
    labels = me.get("labels") or {}
    try:
        import my_name
        parent = json.loads(run("hc", "get", me["parent"]) or "{}") if me.get("parent") else None
        lines.append(identity_line({**me, "address": t}, parent or None, my_name.own_machine()))
    except Exception:
        pass
    try:   # other live agents in this checkout (claude/hooks/shared_checkout.py asks before a branch change)
        import shared_checkout
        s = shared_checkout.shared_line(os.getcwd(), t) if installed("guards") else ""
        if s:
            lines.append(s)
    except Exception:
        pass
    if not me.get("parent"):
        lines.extend([SPAWN_RULE] if installed("parallel") else [])
        lines.append(LABEL_RULE)
    if me.get("parent"):
        lines.append(f"You are a CHILD agent of {me['parent']}: report with `hc send {me['parent']} \"…\"` and do not touch the window.")
    elif "herdr.space" not in labels:
        lines.append("Terminal without a visible tab in the app.")
    try:
        st = json.loads(run(WINDOW, "status") or "{}")
    except ValueError:
        st = {}
    if st.get("layout"):
        lines.append(f"herdr window on this machine: layout `{st['layout']}`" + (" (panels: files, changes, github, ports; `herdr-window do my-tabs.<panel>`)." if st["layout"] == "my" else "."))
    else:
        lines.append("No herdr window on this machine (server or no app): only `hc`.")
    wp = windows_path_line(os.environ.get("PATH"), ssh=os.environ.get("SSH_CONNECTION", ""))
    if wp:
        lines.append(wp)
    ls_out = run("hc", "ls", "--json")
    try:
        ls = json.loads(ls_out or "{}").get("terminals") or []
    except ValueError:
        ls = []
    fb = feedback_here()
    fric = installed("feedback")
    on = fric and fb.mode != "off" and not fb.problem
    if fric and fb.problem:
        lines.append(f"fric records nothing: {fb.problem}. Tell the user.")
    if ls_out and on:   # only if hc answers: without hc (or in tests without herdr) nothing is started
        ensure_agent_log(ls)
    children = [x for x in ls if x.get("parent") == t and x.get("state") == "live"]
    if children:
        lines.append("Live children: " + ", ".join(f"{x.get('name') or x['address']} ({x['address']})" for x in children) + ".")
        gc = grandchildren_summary(ls, t, children)
        if gc:
            lines.append("Grandchildren: " + gc + ".")
    conf = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "my-herdr", "machine")
    try:
        mach = open(conf).read().strip()
    except OSError:
        mach = ""
    if mach and on:
        lines.append(fric_machine_line(mach, fb))
        note = fric_notes_line(fb.push == "ask", unpushed_fric_notes(fb.repo)) if fb.push != "off" else ""
        if note:
            lines.append(note)
    # Closing the feedback loop: unreviewed frictions, as a fact and only to the main session.
    if not me.get("parent"):
        try:
            import retro
            a = retro_notice_today(False, retro.notice()) if fric else ""
            if a:
                lines.append(a)
        except Exception:
            pass
        key = linked_key_line(run("hc", "machine", "ls", "--json")) if installed("machines") else ""
        if key:
            lines.append(key)
        # New herdr version: how to adapt (scripts/new-version.sh = my-version).
        vl = version_line(run("sh", os.path.join(REPO, "scripts", "new-version.sh"), "--status")) if installed("versions") else ""
        if vl:
            lines.append(vl)
    print("\n".join(lines)[:2000])
    return 0

if __name__ == "__main__":
    sys.exit(main())

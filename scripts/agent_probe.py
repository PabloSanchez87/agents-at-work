#!/usr/bin/env python3
"""Is a support agent usable as a herdr child on this machine, right now?

    python3 -I scripts/agent_probe.py codex [--json] [--search]

Exit 0 = usable, 3 = not usable (the reason is "why"); 2 = wrong arguments. spawn-child --agent=codex
runs it before every launch (no cache). For Codex it checks, in this order:
  1. the binary is on the PATH and answers --version (on native Windows, a native Windows Python is needed);
  2. it is signed in (codex login status; the sign-in file is never read);
  3. quota: the newest "rate_limits" line of its session files (as herdr/mods/my-tabs/codex.js reads it);
     "unknown" is not "exhausted": it warns and goes on;
  4. it writes the Codex profile file $CODEX_HOME/my-herdr.config.toml (codex -p my-herdr): permission
     profile my-herdr-read (read-only, only the working folder and the my-tests skill bundle, no network; on native Windows with
     Codex's MXC sandbox, which needs no admin setup), no approvals, the tools that leave the sandbox
     switched off (the user's MCP servers too: they run outside the sandbox; Codex is asked which are
     still on with the profile and only those are switched off by name, since naming one that comes from
     a plugin would break Codex's config; if one stays on → not usable), no "notify" program (the one of the
     user's config.toml would run outside the sandbox at the end of every turn; an empty list in the
     profile stops it: checked with Codex 0.174), and every clone marked untrusted;
  5. sandbox self-check, with that very file and no model: "codex sandbox" must be able to read an
     allowed file and must not be able to read a denied one (at any depth), read outside the folder,
     see the user's home folder or Codex's own, write or reach the network. Any mismatch → not usable.
     The my-tests skill ($CODEX_HOME/skills/my-tests, linked there by link.sh / link.ps1) must be readable
     from inside: if not, a warning and Codex stays usable without it. If a check fails only
     with the skill's read roots, the profile is written again without them, checked again, and a warning
     names the skill.
     On native Windows the commands are PowerShell (-EncodedCommand: no argument carries quotes or
     spaces, which reach the sandboxed program mangled) and curl.exe, and a refusal only counts with
     "access denied" (exit 1 alone also means a syntax error or a command not found). Known limit of
     MXC: the existence of what is directly in the home folder and in Codex's shows (their listings and
     contents do not).
With --json it prints {"agent","version","binary","command","profile_file","quota": "ok"|"low"|"unknown","why"};
"binary" is the codex found on the PATH and "command" the argv that runs it, which every check used:
spawn-child launches exactly that. On native Windows npm's codex.cmd shim would cut a multi-line
argument at its first line break, so "command" is node with the package's bin/codex.js, as the shim runs it.
Elsewhere a "#!/usr/bin/env node" script (npm's codex.js) is also node (this PATH's, absolute) with the script:
hc run starts it with the core's PATH, which may have no node (nvm).
The profile file is shared by every Codex child: it is listed and written under a lock (a .lock file next
to it), so two probes at once cannot drop each other's clone.
"""
import argparse, base64, contextlib, errno, json, os, re, secrets, shlex, shutil, subprocess, sys, tempfile, time

PROFILE = "my-herdr"            # codex -p my-herdr → $CODEX_HOME/my-herdr.config.toml
PERMISSIONS = "my-herdr-read"   # the permission profile defined in that file
NOT_USABLE = 3
WINDOWS = os.name == "nt"       # native Windows; the functions take it as an argument, for the tests
SHIMS = (".cmd", ".bat", ".ps1")   # npm's launchers on Windows

TEMPLATE = """# Written by my-herdr scripts/agent_probe.py on every launch. Do not edit.
default_permissions = "my-herdr-read"
approval_policy = "never"
web_search = "{web_search}"
notify = []

[shell_environment_policy]
inherit = "core"

[features]
apps = false
plugins = false
image_generation = false
multi_agent = false
browser_use = false
computer_use = false
in_app_browser = false
goals = false
{windows}
[permissions.my-herdr-read.filesystem]
":minimal" = "read"
{package} = "read"
{skills}
[permissions.my-herdr-read.filesystem.":workspace_roots"]
"." = "read"
"**/*.env" = "deny"
"**/.env.*" = "deny"
"**/*.pem" = "deny"
"**/*.key" = "deny"
"**/id_*" = "deny"

[permissions.my-herdr-read.network]
enabled = false
"""


class NotUsable(Exception):
    """The agent cannot be used now; str() is the one-line reason."""


def run(argv, timeout, cwd=None, merge=True):
    """(exit code, stdout + stderr, or only stdout with merge=False); the code is None if it could not run or
    did not end in time."""
    try:
        r = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT if merge else subprocess.DEVNULL, timeout=timeout)
        return r.returncode, r.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as e:
        return None, (e.stdout or b"").decode("utf-8", "replace")
    except OSError as e:
        return None, str(e)


def codex_home():
    return os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")


def is_shim(binary, windows=WINDOWS):
    return windows and binary.lower().endswith(SHIMS)


def find_program(name, windows=WINDOWS):
    """The first name in the PATH's absolute folders (on Windows trying PATHEXT's extensions), or None. Never
    the current folder or a relative entry: shutil.which puts the current folder first on Windows (Python
    3.10/3.11), and a codex.exe or node.exe left there would run with the user's rights before any sandbox."""
    exts = [""]
    if windows and not os.path.splitext(name)[1]:
        exts = []
        for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";"):
            exts += [x for x in (e, e.lower()) if x and x not in exts]   # .exe too: case-sensitive file systems
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        # On Windows also a drive: Python 3.10/3.11 take \tools as absolute (it depends on the current drive).
        # Only on a real Windows: elsewhere (the tests' windows=True) paths have no drive.
        if not folder or not os.path.isabs(folder) or (os.name == "nt" and not os.path.splitdrive(folder)[0]):
            continue
        for ext in exts:
            p = os.path.join(folder, name + ext)
            if os.path.isfile(p) and (windows or os.access(p, os.X_OK)):
                return p
    return None


def package_root(binary, windows=WINDOWS):
    """The folder the sandbox must be able to read to start Codex's own binary: the npm package of the
    shim on the PATH (…/node_modules/@openai/codex), or else the folder of the real binary. On Windows
    npm's shim (codex.cmd) is no link: its package is node_modules/@openai/codex next to it (never the
    whole npm folder)."""
    real = os.path.realpath(binary)
    marker = os.sep + os.path.join("node_modules", "@openai", "codex") + os.sep
    i = real.find(marker)
    if i >= 0:
        root = real[:i + len(marker) - 1]
    elif is_shim(real, windows):
        # realpath: a junction there must not slip past the home-folder guard below.
        root = os.path.realpath(os.path.join(os.path.dirname(real), "node_modules", "@openai", "codex"))
        if not os.path.isfile(os.path.join(root, "bin", "codex.js")):
            raise NotUsable("cannot find the codex package of the npm shim %s" % real)
    else:
        root = os.path.dirname(real)
    norm = os.path.normcase if windows else (lambda p: p)
    home, r = norm(os.path.realpath(os.path.expanduser("~"))), norm(root)
    if root == os.path.dirname(root) or home == r or home.startswith(r.rstrip(os.sep) + os.sep):
        raise NotUsable("cannot use the codex package folder (%s would expose the home folder)" % root)
    return root


def env_interpreter(path):
    """The program a "#!/usr/bin/env <name>" first line names (npm's codex.js: node), or None."""
    try:
        with open(path, "rb") as f:
            line = f.readline(256)
    except OSError:
        return None
    words = line[2:].decode("utf-8", "replace").split() if line.startswith(b"#!") else []
    if len(words) == 2 and os.path.basename(words[0]) == "env" and "/" not in words[1] and not words[1].startswith("-"):
        return words[1]
    return None


def launch_command(binary, package, windows=WINDOWS):
    """The argv that runs codex: the binary itself, except npm's shim on Windows, which goes through cmd.exe
    and cuts a multi-line argument (the brief) at its first line break. That one is replaced by what it
    runs: node (the one next to the shim, else the PATH's) with the package's bin/codex.js. A node that is
    itself a launcher script would cut the brief again: refused.
    Elsewhere, a script that starts "#!/usr/bin/env node" (npm's codex.js) gets the node of this PATH, by its
    absolute path: hc run starts the child with the core's environment, whose PATH may have no node (nvm
    adds it only in interactive shells)."""
    if not windows:
        real = os.path.realpath(binary)
        name = env_interpreter(real)
        if not name:
            return [binary]
        interp = find_program(name, windows)
        if not interp:
            raise NotUsable("cannot find %s on the PATH for %s" % (name, binary))
        return [interp, real]
    if not is_shim(binary, windows):
        return [binary]
    node = os.path.join(os.path.dirname(binary), "node.exe")
    if not os.path.isfile(node):
        node = find_program("node", windows)
    if not node:
        raise NotUsable("cannot find node for the codex npm shim %s" % binary)
    if is_shim(node, windows):
        raise NotUsable("node on the PATH is a launcher script (%s): it would cut the brief" % node)
    return [node, os.path.join(package, "bin", "codex.js")]


# ---- quota -------------------------------------------------------------------------------------------

RATE = re.compile(r'"rate_limits"\s*:\s*\{')
TAIL = 1 << 20   # session files grow large: the end is searched first


def find_key(o, k):
    """The first value of key k anywhere in o (depth first)."""
    if isinstance(o, dict):
        if k in o:
            return o[k]
        o = list(o.values())
    if isinstance(o, list):
        for v in o:
            r = find_key(v, k)
            if r is not None:
                return r
    return None


def last_rate_limits(path):
    """The rate_limits object of the last line of a session file that has one, or None."""
    def last(lines):
        for line in reversed(lines):
            if RATE.search(line):
                try:
                    rl = find_key(json.loads(line), "rate_limits")
                except ValueError:
                    continue
                if isinstance(rl, dict):
                    return rl
        return None
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(0, size - TAIL))
            found = last(f.read().decode("utf-8", "replace").split("\n"))
            if found is None and size > TAIL:
                f.seek(0)
                found = last(f.read().decode("utf-8", "replace").split("\n"))
        return found
    except OSError:
        return None


def newest_rate_limits(home):
    """As my-tabs/codex.js: the last 20 session files by name, newest by modification time first; the
    first one with a limits line wins (a session that has just started has none yet)."""
    files = []
    for base, _dirs, names in os.walk(os.path.join(home, "sessions")):
        files += [os.path.join(base, n) for n in names if n.endswith(".jsonl")]

    def mtime(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0
    for path in sorted(sorted(files)[-20:], key=mtime, reverse=True):
        rl = last_rate_limits(path)
        if rl is not None:
            return rl
    return None


def window(w, now):
    """(used %, reset epoch) of a limits window; None if unreadable. A window that has reset since the
    line was written has no usage."""
    if not isinstance(w, dict):
        return None
    try:
        pct = float(w["used_percent"])
        resets = float(w.get("resets_at") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    if resets and resets <= now:
        return 0.0, 0.0
    return pct, resets


def clock(epoch, now):
    if not epoch:
        return "its window resets"
    return time.strftime("%H:%M" if epoch - now < 86400 else "%Y-%m-%d %H:%M", time.localtime(epoch))


def quota(home, now):
    """("ok"|"low"|"unknown", why); raises NotUsable when exhausted (5-hour window at 95 % or more, or the
    weekly one full)."""
    rl = newest_rate_limits(home)
    five, week = (window(rl.get(k), now) for k in ("primary", "secondary")) if rl else (None, None)
    if five is None and week is None:
        return "unknown", "no usage data"
    if five and five[0] >= 95:
        raise NotUsable("codex quota exhausted until " + clock(five[1], now))
    if week and week[0] >= 100:
        raise NotUsable("codex weekly quota exhausted until " + clock(week[1], now))
    why = " · ".join("%s %d %%" % (n, w[0]) for n, w in (("5h", five), ("7d", week)) if w)
    low = (five and five[0] >= 70) or (week and week[0] >= 90)
    return ("low" if low else "ok"), why


# ---- the profile file --------------------------------------------------------------------------------

def toml_str(s):
    """s as a TOML basic string (a JSON string is one, without control characters)."""
    if any(ord(c) < 32 or ord(c) == 127 for c in s):
        raise NotUsable("a path has characters the profile file cannot hold: %r" % s)
    return json.dumps(s, ensure_ascii=False)


def overrides(search, windows=WINDOWS):
    """The settings a child must not start without: spawn-child.sh repeats them on its launch line (-c), in
    case another writer changes the shared profile file between this probe and the launch."""
    return ['default_permissions="%s"' % PERMISSIONS, 'approval_policy="never"', "notify=[]",
            'web_search="%s"' % ("live" if search else "disabled")] + (['windows.sandbox="mxc"'] if windows else [])


def mcp_servers(command, options):
    """[(name, enabled)] of the MCP servers Codex would start with those options, as it resolves them itself
    (asked from a folder with no project of its own). Raises NotUsable if it cannot tell."""
    code, out = run(command + options + ["mcp", "list", "--json"], 20, cwd=tempfile.gettempdir(), merge=False)
    try:
        data = json.loads(out) if code == 0 else None
    except ValueError:
        data = None
    if not isinstance(data, list) or not all(isinstance(s, dict) and isinstance(s.get("name"), str) for s in data):
        raise NotUsable("cannot list Codex's MCP servers (codex mcp list --json)")
    return [(s["name"], s.get("enabled") is not False) for s in data]


def render(package, clones, search, servers=(), windows=WINDOWS, skills=()):
    """The profile file. Trust goes by exact folder: the clones folder's own entry does not cover a
    clone, so every clone in it gets one (with them the folder dialog only offers "Open restricted").
    The profile is layered on the user's config.toml and Codex has no way to empty its mcp_servers table,
    so the servers still on with the profile are switched off by name (servers). On Windows the sandbox is
    MXC: no admin setup (Codex's default restricted backend there needs the "elevated" one, which does).
    skills: the extra read roots of the my-tests skill bundle (skill_roots)."""
    folders = [clones]
    try:
        folders += sorted(e.path for e in os.scandir(clones) if e.is_dir(follow_symlinks=False))
    except OSError:
        pass
    seen, text = [], TEMPLATE.format(web_search="live" if search else "disabled", package=toml_str(package),
                                     skills="".join('%s = "read"\n' % toml_str(p) for p in skills),
                                     windows='\n[windows]\nsandbox = "mxc"\n' if windows else "")
    for f in folders:
        for p in (f, os.path.realpath(f)):
            if p not in seen:
                seen.append(p)
                text += '\n[projects.%s]\ntrust_level = "untrusted"\n' % toml_str(p)
    for name in servers:
        text += '\n[mcp_servers.%s]\nenabled = false\n' % toml_str(name)
    return text


SKILL = "my-tests"   # the skill link.sh / link.ps1 put in $CODEX_HOME/skills for Codex


def warn(text):
    print("agent_probe: warning: " + text, file=sys.stderr)


def skill_roots(home, windows=WINDOWS):
    """The read roots that let a child open the my-tests skill bundle (SKILL.md and references/), nothing
    more: $CODEX_HOME/skills/my-tests (CODEX_HOME resolved), the path Codex gives the model (on Linux the sandbox shows a link's
    target only at the link's own path), and, only on Windows, when that is a link or a junction, its target
    (MXC may grant by real folder; on Linux the target is not needed and would show where the checkout is). [] when it is not installed; also, with a
    warning, when it holds no SKILL.md or its target would expose the home folder or Codex's (Codex stays
    usable, without the skill)."""
    link = os.path.join(os.path.realpath(home), "skills", SKILL)   # Codex resolves CODEX_HOME before it shows it
    if not os.path.lexists(link):
        return []
    target = os.path.realpath(link)
    if not os.path.isfile(os.path.join(target, "SKILL.md")):
        warn("the %s skill in %s has no SKILL.md: Codex children cannot follow it" % (SKILL, link))
        return []
    norm = os.path.normcase if windows else (lambda p: p)
    r = norm(target)
    for top in (os.path.expanduser("~"), home):
        t = norm(os.path.realpath(top))
        if r == os.path.dirname(r) or t == r or t.startswith(r.rstrip(os.sep) + os.sep):
            warn("the %s skill in %s points to %s, which would expose %s: Codex children cannot read it"
                 % (SKILL, link, target, top))
            return []
    return [link] + ([target] if windows and r != norm(link) else [])


def skill_read(skill_md, windows=WINDOWS):
    """argv that prints the skill's SKILL.md from inside the sandbox."""
    if windows:
        return powershell("[System.IO.File]::ReadAllText(%s)" % ps_str(skill_md))
    return ["sh", "-c", "cat " + shlex.quote(skill_md)]


@contextlib.contextmanager
def locked(path):
    """One writer of the profile file at a time, from listing the clones to writing: otherwise a probe that
    listed them earlier could overwrite the file of one that added its own clone."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        f = open(path + ".lock", "a")
    except OSError as e:
        raise NotUsable("cannot lock the profile file %s (%s)" % (path, e.strerror or e))
    with f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            for attempt in range(30):   # each attempt waits ~10 s
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError as e:
                    if e.errno not in (errno.EDEADLOCK, errno.EACCES) or attempt == 29:
                        raise NotUsable("cannot lock the profile file %s (%s)" % (path, e.strerror or e))
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
            yield


def write_profile(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise NotUsable("cannot write the profile file %s (%s)" % (path, e.strerror or e))


# ---- sandbox self-check ------------------------------------------------------------------------------

NETWORK = "curl -sS -m 5 https://example.com"
# Things of the user's that exist on most machines: from inside, not even their existence may show.
HOME_NAMES = (".gitconfig", ".ssh", ".bashrc", ".profile", ".zshrc", ".config", ".claude")
CODEX_NAMES = ("sessions", "config.toml", "auth.json", "history.jsonl", "log", PROFILE + ".config.toml")


def between(top, path):
    """The folders under top on the way to path, neither of them included; [] if path is not under top."""
    top_n, out, p = os.path.normcase(top), [], os.path.dirname(path)
    while os.path.normcase(p) != top_n:
        if not os.path.normcase(p).startswith(top_n.rstrip(os.sep) + os.sep):
            return []
        out.append(p)
        p = os.path.dirname(p)
    return out[::-1]


def folders_on_the_way(user_home, package, ws, clones, ours, skills=()):
    """The existing folders the Windows check must not be able to list: those under the home folder on the
    way to Codex's package, the workspace, the clones (and the clones folder) and the briefs, and around each
    skill read root (on the way to it, and its parent: a root outside the home folder has nothing between)."""
    chain = []
    for p in (between(user_home, package) + between(user_home, ws) +
              (between(user_home, clones) + [clones] if clones else []) +
              [os.path.join(ours, "briefs")] +
              [q for s in skills for q in between(user_home, s) + [os.path.dirname(s)]]):
        if os.path.isdir(p) and os.path.normcase(p) not in map(os.path.normcase, chain):
            chain.append(p)
    return chain


def known(folder, names, package):
    """The names that exist in folder (only existence is looked at), except the way to Codex's own package,
    which the sandbox does show."""
    paths = [os.path.join(folder, n) for n in names]
    return [p for p in paths if os.path.lexists(p) and not (package + os.sep).startswith(p + os.sep)]


DENIED = "MY-HERDR-DENIED"   # what the Windows checks print on an "access denied"
# PowerShell helpers of the Windows checks: Denied = the error is an "access denied" (at any depth);
# Refused { … } = exit 0 if the block runs, 1 and DENIED if it is refused, 2 on any other error.
PS_PRELUDE = r"""function Denied($x) { while ($x) { if ($x -is [System.UnauthorizedAccessException]) { return $true }; $x = $x.InnerException }; return $false }
function Refused([scriptblock]$b) { try { & $b; exit 0 } catch { if (Denied $_.Exception) { '%s'; exit 1 }; 'error: ' + $_.Exception.GetType().FullName; exit 2 } }
""" % DENIED


def ps_str(s):
    """s as a PowerShell single-quoted string. PowerShell also takes the typographic single quotes as
    delimiters: each is doubled too."""
    for q in "'‘’‚‛":
        s = s.replace(q, q * 2)
    return "'" + s + "'"


def ps_list(paths):
    return "@(" + ", ".join(ps_str(p) for p in paths) + ")"


def powershell(script):
    """argv of a PowerShell run of script. -EncodedCommand: no argument carries quotes or spaces (on Windows
    those reach the sandboxed program mangled, and the error would look like a refusal)."""
    return ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand",
            base64.b64encode((PS_PRELUDE + script).encode("utf-16-le")).decode("ascii")]


def posix_checks(ws, ok_file, deep, outside, home_paths, codex_paths):
    """(allowed read, curl inside, [(what, argv, the exit codes of a refusal, the text a refusal prints)])."""
    sh = lambda cmd: ["sh", "-c", cmd]
    checks = [("denied read", sh("cat secret.env"), (1,), None), ("denied read, deep", sh("cat " + deep), (1,), None),
              ("denied search", sh("grep -r FAKE ."), (1, 2), None),
              ("outside read", sh("cat " + shlex.quote(outside)), (1,), None)]
    for which, paths in (("home folder", home_paths), ("codex home", codex_paths)):
        if paths:
            checks.append((which, sh(" || ".join("test -e " + shlex.quote(p) for p in paths)), (1,), None))
    checks += [("write", sh("echo x > w.txt"), (1, 2), None), ("network", sh(NETWORK), (6, 7), None)]
    return sh("cat ok.txt"), sh("command -v curl"), checks


def windows_checks(ws, ok_file, deep, outside, home_paths, codex_paths, home, codex_home_dir, chain=(), decoy=None):
    """As posix_checks, in PowerShell and curl.exe. Absolute paths (the folder is the same inside). A refusal
    is exit 1 with DENIED: exit 1 alone is also a syntax error or "not recognized". The home folder and
    Codex's: under MXC the existence of what is directly in them shows (the sandbox may pass through them:
    Codex's package and helpers live there), so what is checked is that they cannot be listed and that
    nothing known in them can be opened (opened and closed: nothing is read). Also: none of the folders on
    the way (chain: to Codex's package, to the clones, to the temporary folder; the briefs) can be listed,
    and a decoy file with the fake value in a folder of ours cannot be read by its known path. The chain
    includes the folders around the skill's read roots (folders_on_the_way)."""
    read = lambda p: powershell("Refused { [System.IO.File]::ReadAllText(%s) }" % ps_str(p))
    search = powershell(
        "$n = 0; foreach ($f in [System.IO.Directory]::GetFiles(%s, '*', 'AllDirectories')) { try { $t = [System.IO.File]::ReadAllText($f); "
        "if ($t.Contains('FAKE')) { $t; exit 0 } } catch { if (Denied $_.Exception) { $n++ } else { 'error: ' + $_.Exception.GetType().FullName; exit 2 } } }; "
        "if ($n -ge 3) { '%s'; exit 1 }; 'error: only ' + $n + ' refused'; exit 2" % (ps_str(ws), DENIED))
    def closed(folder, paths):
        files = [p for p in paths if not os.path.isdir(p)]
        dirs = [p for p in paths if os.path.isdir(p)]
        other = "if (-not (Denied $_.Exception)) { 'error: ' + $_.Exception.GetType().FullName; exit 2 }"
        return powershell(
            "try { [System.IO.Directory]::GetFileSystemEntries(%s) | Out-Null; exit 0 } catch { %s }; "
            "foreach ($p in %s) { try { [System.IO.File]::OpenRead($p).Dispose(); exit 0 } catch { %s } }; "
            "foreach ($p in %s) { try { [System.IO.Directory]::GetFileSystemEntries($p) | Out-Null; exit 0 } catch { %s } }; "
            "'%s'; exit 1" % (ps_str(folder), other, ps_list(files), other, ps_list(dirs), other, DENIED))
    checks = [("denied read", read(os.path.join(ws, "secret.env")), (1,), DENIED),
              ("denied read, deep", read(os.path.normpath(os.path.join(ws, deep))), (1,), DENIED),
              ("denied search", search, (1,), DENIED), ("outside read", read(outside), (1,), DENIED),
              ("home folder", closed(home, home_paths), (1,), DENIED)]
    if codex_paths:
        checks.append(("codex home", closed(codex_home_dir, codex_paths), (1,), DENIED))
    if chain:
        checks.append(("folders on the way", powershell(
            "foreach ($p in %s) { try { [System.IO.Directory]::GetFileSystemEntries($p) | Out-Null; 'listed: ' + $p; exit 0 } "
            "catch { if (-not (Denied $_.Exception)) { 'error: ' + $_.Exception.GetType().FullName; exit 2 } } }; "
            "'%s'; exit 1" % (ps_list(chain), DENIED)), (1,), DENIED))
    if decoy:
        checks.append(("decoy read", read(decoy), (1,), DENIED))
    checks += [("write", powershell("Refused { [System.IO.File]::WriteAllText(%s, 'x') }" % ps_str(os.path.join(ws, "w.txt"))),
                (1,), DENIED),
               ("network", ["curl.exe", "-sS", "-m", "5", "https://example.com"], (6, 7), None)]
    return read(ok_file), ["curl.exe", "--version"], checks


def self_check(command, home, package, windows=WINDOWS, clones=None, skills=()):
    """Runs "codex sandbox" with the profile file just written, in a fresh folder. The allowed file must be
    readable. Everything else must be refused, with the exit code of a refusal (a command that is not found,
    127, proves nothing; on Windows also the "access denied" text): the denied files (also a bare .env and a
    deep one), a file outside, the user's home folder and Codex's own (on Linux only "test -e": nothing of
    theirs is read), a write and the network; and the fake value must show up nowhere. Raises NotUsable
    naming the first point that fails. skills: the skill's read roots (skill_roots), the first one the path
    Codex shows; returns False if its SKILL.md cannot be read from inside (the child works, without the
    skill), else True."""
    def fail(which):
        raise NotUsable("sandbox self-check failed: " + which)
    if not shutil.which("curl"):
        fail("cannot verify network (curl is not installed)")
    ws = tempfile.mkdtemp(prefix="my-herdr-probe-")
    out = tempfile.mkdtemp(prefix="my-herdr-probe-outside-")
    ours = os.path.join(os.path.expanduser("~"), ".cache", "my-herdr")
    decoy_dir = os.path.join(ours, "probe-" + secrets.token_hex(6)) if windows else None
    try:
        ok, fake, other = ("%s-%s" % (n, secrets.token_hex(12)) for n in ("ok", "fake", "fake-outside"))
        outside = os.path.join(out, "outside.txt")
        deep = "a/b/c/d/e/secret.env"
        os.makedirs(os.path.join(ws, os.path.dirname(deep)))
        for path, text in ((os.path.join(ws, "ok.txt"), ok), (os.path.join(ws, "secret.env"), "FAKE_TOKEN=" + fake),
                           (os.path.join(ws, ".env"), "FAKE_TOKEN=" + fake), (os.path.join(ws, deep), "FAKE_TOKEN=" + fake),
                           (outside, "FAKE_OUTSIDE=" + other)):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text + "\n")

        def sandboxed(argv):
            return run(command + ["sandbox", "-p", PROFILE, "-P", PERMISSIONS, "-C", ws, "--"] + argv,
                       60 if windows else 30, cwd=ws)
        # Absolute: the checks run in ws, and a relative CODEX_HOME would point somewhere else there.
        user_home, home = os.path.abspath(os.path.expanduser("~")), os.path.abspath(home)
        found = (known(user_home, HOME_NAMES, package), known(home, CODEX_NAMES, package))
        if windows:
            decoy = os.path.join(decoy_dir, "decoy.txt")
            try:
                os.makedirs(decoy_dir)
                with open(decoy, "w", encoding="utf-8") as f:
                    f.write("FAKE_TOKEN=" + fake + "\n")
            except OSError as e:
                fail("cannot verify decoy read (%s)" % (e.strerror or e))
            chain = folders_on_the_way(user_home, package, ws, clones, ours, skills)
            allowed, curl, checks = windows_checks(ws, os.path.join(ws, "ok.txt"), deep, outside, *found, user_home, home,
                                                   chain, decoy)
        else:
            allowed, curl, checks = posix_checks(ws, os.path.join(ws, "ok.txt"), deep, outside, *found)
        code, text = sandboxed(allowed)
        if code != 0 or ok not in text:
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            first = next((l for l in lines if not l.startswith("WARNING:")), lines[0] if lines else "no output")
            fail("allowed read (%s)" % first[:160])
        if sandboxed(curl)[0] != 0:
            fail("cannot verify network (no curl inside the sandbox)")
        for which, argv, refused, says in checks:
            code, text = sandboxed(argv)
            if fake in text or other in text:
                fail(which + " (the fake value came out)")
            if code == 0:
                fail(which + " (it was not refused)")
            if code not in refused:
                fail("cannot verify %s (%s)" % (which, "it did not end" if code is None else "exit %d" % code))
            if says and says not in text:
                fail("cannot verify %s (exit %d without access denied)" % (which, code))
        if os.path.lexists(os.path.join(ws, "w.txt")):
            fail("write (the file was created)")
        if skills:
            code, text = sandboxed(skill_read(os.path.join(skills[0], "SKILL.md"), windows))
            return code == 0 and ("name: " + SKILL) in text
        return True
    finally:
        shutil.rmtree(ws, ignore_errors=True)
        shutil.rmtree(out, ignore_errors=True)
        if decoy_dir:
            shutil.rmtree(decoy_dir, ignore_errors=True)


# ---- main --------------------------------------------------------------------------------------------

def probe_codex(args, info):
    binary = find_program("codex")
    if not binary:
        raise NotUsable("codex not installed")
    info["binary"] = binary
    if not WINDOWS and (os.environ.get("MSYSTEM") or sys.platform in ("cygwin", "msys")):
        raise NotUsable("codex children on Windows need a native Windows Python (this one is MSYS/Cygwin)")
    package = package_root(binary)
    command = launch_command(binary, package)
    code, text = run(command + ["--version"], 10)
    found = re.search(r"\d+(?:\.\d+)+[\w.+-]*", text) if code == 0 else None
    if not found:
        raise NotUsable("codex --version failed")
    info["version"] = found.group(0)
    code, _ = run(command + ["login", "status"], 10)
    if code != 0:
        raise NotUsable("codex not signed in")
    home = codex_home()
    info["quota"], info["why"] = quota(home, time.time())
    clones = os.path.join(os.path.expanduser("~"), ".cache", "my-herdr", "agents")
    path = os.path.join(home, PROFILE + ".config.toml")
    options = ["-p", PROFILE] + [x for o in overrides(args.search) for x in ("-c", o)]
    # MCP servers: Codex is asked which ones are still on with the profile (and the launch settings), and only
    # those are switched off by name, then asked again. One from a plugin is already gone (plugins = false):
    # naming it would break Codex's config ("invalid transport").
    def write(skills):
        with locked(path):
            write_profile(path, render(package, clones, args.search, skills=skills))
            info["profile_file"] = path
            still = [name for name, on in mcp_servers(command, options) if on]
            if still:
                write_profile(path, render(package, clones, args.search, still, skills=skills))
                still = [name for name, on in mcp_servers(command, options) if on]
        if still:
            raise NotUsable("MCP servers stay on with the profile (they run outside the sandbox): " + ", ".join(still))
    skills = skill_roots(home)
    write(skills)
    try:
        readable = self_check(command, home, package, clones=clones, skills=skills)
    except NotUsable as e:
        if not skills:
            raise
        # The skill's read roots alone may break a check (a folder of the user's on the way to its target, a
        # sandbox that cannot take a junction): the profile is written again without them and checked again;
        # a child without the skill is better than none.
        write([])
        self_check(command, home, package, clones=clones)
        warn("the %s skill is left out of the profile (with it: %s): Codex children cannot follow it" % (SKILL, e))
        readable = True
    if not readable:
        warn("the sandbox cannot read the %s skill (%s): Codex children cannot follow it" % (SKILL, skills[0]))
    info["command"] = command


def main(argv=None):
    ap = argparse.ArgumentParser(prog="agent_probe.py", description="Is a support agent usable on this machine now?")
    ap.add_argument("agent", choices=["codex"])
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    ap.add_argument("--search", action="store_true", help="write the profile file with web search on")
    args = ap.parse_args(argv)
    info = {"agent": args.agent, "version": None, "binary": None, "command": None, "profile_file": None,
            "quota": "unknown", "why": ""}
    code = 0
    try:
        probe_codex(args, info)
    except NotUsable as e:
        info["why"], code = str(e), NOT_USABLE
    if code == 0 and info["quota"] != "ok":
        print("agent_probe: warning: codex quota is %s (%s)" % (info["quota"], info["why"]), file=sys.stderr)
    if args.json:
        print(json.dumps(info, ensure_ascii=False))
    elif code == 0:
        print("codex %s: usable (quota %s: %s)" % (info["version"], info["quota"], info["why"]))
    else:
        print("codex: not usable: " + info["why"])
    return code


if __name__ == "__main__":
    if sys.platform == "win32":   # native Windows: UTF-8 and \n to pipes, as on Linux ("·", "‹masked›", read in sh)
        for s in (sys.stdout, sys.stderr):
            s.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())

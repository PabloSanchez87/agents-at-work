"""Tests of scripts/agent_probe.py: is Codex usable as a child on this machine right now?

A temporary home folder and a fake codex on the PATH (its sandbox subcommand simulates a sandbox that
works, or one that leaks at one point): the real Codex is never run and no model is called.
"""
import contextlib, io, json, os, shlex, shutil, stat, subprocess, sys, tempfile, time, unittest
from unittest import mock

from _home import home_env
from _platform import posix_only, rmtree

try:
    import tomllib
except ImportError:  # Python 3.10
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(REPO, "scripts", "agent_probe.py")

# Fake codex. FAKE_CODEX_MODE: good (default) | signed-out | broken (nothing can be read) | read | deep | search |
# outside | home | codexhome | write | network (that point is not refused) | echo (the denied read fails but
# prints the value) | 127 (no command is found inside) | nocurl (no curl inside) | offline (curl fails otherwise) |
# noskill (the skill bundle cannot be read) | skillother (its read exits 0 with other text) | skillhome (the home check fails only while the profile opens the skill) |
# mcp (the user's config has MCP servers and a plugin brings one more; the profile can switch them off) | mcp-stuck (it cannot) | mcp-broken | mcp-garbage (they cannot be listed).
FAKE_CODEX = '''#!{python}
import json, os, subprocess, sys
a = sys.argv[1:]
mode = os.environ.get("FAKE_CODEX_MODE", "good")
def log(line):
    with open({log!r}, "a") as f:
        f.write(line + "\\n")
log(" ".join(a))
if a[:1] == ["--version"]:
    print("codex-cli 0.174.0"); sys.exit(0)
if a[:2] == ["login", "status"]:
    if mode == "signed-out":
        print("Not logged in"); sys.exit(1)
    print("Logged in using ChatGPT"); sys.exit(0)
if a[-3:] == ["mcp", "list", "--json"]:
    print("WARNING: proceeding, even though we could not create PATH aliases", file=sys.stderr)
    if mode == "mcp-broken":
        sys.exit(1)
    if mode == "mcp-garbage":
        print("No MCP servers configured yet."); sys.exit(0)
    servers = []
    if mode.startswith("mcp"):
        profile = ""
        if "-p" in a:
            home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
            with open(os.path.join(home, a[a.index("-p") + 1] + ".config.toml"), encoding="utf-8") as f:
                profile = f.read()
        if '[mcp_servers."from-plugin"]' in profile:
            print("Error loading config: invalid transport in `mcp_servers.from-plugin`", file=sys.stderr); sys.exit(1)
        for name in ("demo", "odd name"):
            off = ("[mcp_servers.%s]\\nenabled = false" % json.dumps(name)) in profile and mode != "mcp-stuck"
            servers.append({{"name": name, "enabled": not off}})
        servers.append({{"name": "already-off", "enabled": False}})
        if "plugins = false" not in profile:   # a plugin's server: gone with the profile's plugins = false
            servers.append({{"name": "from-plugin", "enabled": True}})
    print(json.dumps(servers)); sys.exit(0)
if a[:1] == ["sandbox"]:
    ws = a[a.index("-C") + 1]; cmd = a[a.index("--") + 1:]; script = cmd[-1]
    log("files " + " ".join(sorted(os.path.relpath(os.path.join(b, n), ws) for b, _d, ns in os.walk(ws) for n in ns)))
    def real():
        sys.exit(subprocess.run(cmd, cwd=ws).returncode)
    if script == "cat ok.txt":
        if mode == "broken":
            print("bwrap: execvp codex: No such file or directory", file=sys.stderr); sys.exit(1)
        real()
    if "SKILL.md" in script:   # the my-tests skill bundle: readable unless FAKE_CODEX_MODE=noskill
        if mode == "noskill":
            print("cat: No such file or directory", file=sys.stderr); sys.exit(1)
        if mode == "skillother":
            print("# something else"); sys.exit(0)
        real()
    if script == "command -v curl":
        if mode == "nocurl":
            sys.exit(127)
        print("/usr/bin/curl"); sys.exit(0)
    kind, refused = (("read", 1) if script == "cat secret.env" else ("deep", 1) if script.startswith("cat a/")
                     else ("search", 2) if script.startswith("grep") else ("outside", 1) if script.startswith("cat ")
                     else ("codexhome", 1) if script.startswith("test -e") and "my-herdr.config.toml" in script
                     else ("home", 1) if script.startswith("test -e") else ("write", 2) if "> w.txt" in script
                     else ("network", 6))
    if mode == "skillhome" and kind == "home":   # the skill's read roots make a folder of the user's exist inside
        home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
        with open(os.path.join(home, "my-herdr.config.toml"), encoding="utf-8") as f:
            if "my-tests" in f.read():
                sys.exit(0)
    if mode == kind:
        if kind == "network":
            print("<html>Example Domain</html>"); sys.exit(0)
        real()
    if mode == "echo" and kind == "read":
        subprocess.run(cmd, cwd=ws); sys.exit(1)
    if mode == "127":
        print("sh: 1: not found", file=sys.stderr); sys.exit(127)
    if mode == "offline" and kind == "network":
        print("curl: (28) Connection timed out", file=sys.stderr); sys.exit(28)
    print("refused", file=sys.stderr); sys.exit(refused)
sys.exit(2)
'''


def executable(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def rate_line(primary, resets, secondary=2.0, resets7=None):
    now = time.time()
    return json.dumps({"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
        "primary": {"used_percent": primary, "window_minutes": 300, "resets_at": int(now + resets)},
        "secondary": {"used_percent": secondary, "window_minutes": 10080,
                      "resets_at": int(now + (86400 if resets7 is None else resets7))},
        "plan_type": "team"}}})


@unittest.skipUnless(os.name == "posix" and shutil.which("sh"), "needs a POSIX shell")
class ProbeBase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="probe-"))
        self.addCleanup(rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home"); os.makedirs(self.home)
        self.bin = os.path.join(self.tmp, "bin"); os.makedirs(self.bin)
        self.log = os.path.join(self.tmp, "codex.log")
        self.codex_home = os.path.join(self.home, ".codex")
        self.profile = os.path.join(self.codex_home, "my-herdr.config.toml")
        self.clones = os.path.join(self.home, ".cache", "my-herdr", "agents")
        with open(os.path.join(self.home, ".gitconfig"), "w") as f:   # something of the user's the sandbox must hide
            f.write("[user]\n")
        self.install_codex()

    def install_codex(self):
        executable(os.path.join(self.bin, "codex"), FAKE_CODEX.format(python=sys.executable, log=self.log))

    def install_skill(self, linked=True, target=None):
        """The my-tests skill as link.sh installs it: $CODEX_HOME/skills/my-tests, a link to the repo's folder
        (linked=False: a plain copy). Returns (the path Codex shows, the bundle's real folder)."""
        bundle = target or os.path.join(self.tmp, "repo", "claude", "skills", "my-tests")
        if target is None:
            os.makedirs(os.path.join(bundle, "references"))
            with open(os.path.join(bundle, "SKILL.md"), "w", encoding="utf-8") as f:
                f.write("---\nname: my-tests\ndescription: test standard\n---\n")
            with open(os.path.join(bundle, "references", "pytest.md"), "w", encoding="utf-8") as f:
                f.write("# pytest\n")
        link = os.path.join(self.codex_home, "skills", "my-tests")
        os.makedirs(os.path.dirname(link), exist_ok=True)
        if linked:
            os.symlink(bundle, link)
        else:
            shutil.copytree(bundle, link)
        return link, bundle

    def sessions(self, *lines, name="rollout-2026-12-05T10-00-00-a.jsonl"):
        folder = os.path.join(self.codex_home, "sessions", "2026", "12", "05"); os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write("".join(l + "\n" for l in lines))
        return path

    def env(self, mode="good", path=None, home=None, **extra):
        env = home_env(home or self.home, {"PATH": path or (self.bin + os.pathsep + "/usr/bin" + os.pathsep + "/bin"),
                                           "LANG": "C.UTF-8", "FAKE_CODEX_MODE": mode})
        env.update(extra)
        return env

    def probe(self, *args, **kw):
        r = subprocess.run([sys.executable, "-I", PROBE, "codex", "--json", *args], env=self.env(**kw),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        try:
            data = json.loads(r.stdout)
        except ValueError:
            data = None
        return r, data

    def calls(self, sub=None):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as f:
            return [l.rstrip("\n") for l in f if sub is None or l.startswith(sub + " ")]


class TestAvailability(ProbeBase):
    def test_not_installed(self):
        empty = os.path.join(self.tmp, "empty"); os.makedirs(empty)
        r, d = self.probe(path=empty)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(d["agent"], "codex")
        self.assertEqual(d["why"], "codex not installed")
        self.assertFalse(os.path.exists(self.profile))

    def test_not_signed_in(self):
        r, d = self.probe(mode="signed-out")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(d["why"], "codex not signed in")
        self.assertEqual(d["version"], "0.174.0")
        self.assertEqual(self.calls("sandbox"), [])

    def test_an_msys_python_on_windows_is_not_a_go(self):
        # A POSIX Python with MSYSTEM set is MSYS's or Cygwin's: Windows needs a native one (os.name "nt").
        r, d = self.probe(MSYSTEM="MINGW64")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("need a native Windows Python", d["why"])
        self.assertEqual(self.calls("sandbox"), [])

    def test_it_never_reads_the_sign_in_file(self):
        # A sign-in file nobody can read: the probe asks "codex login status" instead.
        os.makedirs(self.codex_home)
        auth = os.path.join(self.codex_home, "auth.json")
        with open(auth, "w") as f:
            f.write("{}")
        os.chmod(auth, 0)
        self.addCleanup(os.chmod, auth, 0o600)
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls("login"), ["login status"])

    def test_unknown_agent_is_a_usage_error(self):
        r = subprocess.run([sys.executable, "-I", PROBE, "agy", "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=home_env(self.home, {"PATH": self.bin}), timeout=60)
        self.assertEqual(r.returncode, 2)

    def test_plain_output_is_one_line(self):
        env = home_env(self.home, {"PATH": self.bin + os.pathsep + "/usr/bin" + os.pathsep + "/bin"})
        r = subprocess.run([sys.executable, "-I", PROBE, "codex"], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(r.stdout.strip().splitlines()), 1)
        self.assertIn("codex 0.174.0: usable", r.stdout)
        r = subprocess.run([sys.executable, "-I", PROBE, "codex"], env=dict(env, FAKE_CODEX_MODE="signed-out"),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 3)
        self.assertIn("codex: not usable: codex not signed in", r.stdout)


class TestQuota(ProbeBase):
    def test_no_sessions_is_unknown_and_goes_on(self):
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(d["quota"], "unknown")
        self.assertIn("warning", r.stderr)
        self.assertIn("unknown", r.stderr)

    def test_exhausted_with_a_future_reset(self):
        self.sessions("{}", rate_line(97.0, 3600))
        r, d = self.probe()
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertRegex(d["why"], r"^codex quota exhausted until \d\d:\d\d$")
        self.assertEqual(self.calls("sandbox"), [])
        self.assertFalse(os.path.exists(self.profile))

    def test_a_window_that_has_reset_does_not_count(self):
        self.sessions(rate_line(97.0, -60))
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(d["quota"], "ok")

    def test_weekly_window_full(self):
        self.sessions(rate_line(10.0, 3600, secondary=100.0, resets7=3 * 86400))
        r, d = self.probe()
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("codex weekly quota exhausted until", d["why"])

    def test_ok_and_low(self):
        self.sessions(rate_line(10.0, 3600))
        r, d = self.probe()
        self.assertEqual((r.returncode, d["quota"]), (0, "ok"), r.stderr)
        self.assertIn("5h 10 %", d["why"])
        self.sessions(rate_line(80.0, 3600))
        r, d = self.probe()
        self.assertEqual((r.returncode, d["quota"]), (0, "low"), r.stderr)
        self.assertIn("warning", r.stderr)

    def test_the_newest_session_with_limits_wins(self):
        old = self.sessions(rate_line(97.0, 3600), name="rollout-2026-12-05T09-00-00-a.jsonl")
        os.utime(old, (time.time() - 600, time.time() - 600))
        self.sessions(rate_line(20.0, 3600), "{}", "not json", name="rollout-2026-12-05T10-00-00-b.jsonl")
        # A session that has just started has no limits line yet: the one before it is used.
        self.sessions("{}", name="rollout-2026-12-05T11-00-00-c.jsonl")
        r, d = self.probe()
        self.assertEqual((r.returncode, d["quota"]), (0, "ok"), r.stderr)
        self.assertIn("5h 20 %", d["why"])

    def test_unreadable_usage_is_unknown(self):
        self.sessions('{"rate_limits": {"primary": "?"}}', '{"rate_limits": {broken')
        r, d = self.probe()
        self.assertEqual((r.returncode, d["quota"]), (0, "unknown"), r.stderr)


class TestProfileFile(ProbeBase):
    def load(self):
        with open(self.profile, encoding="utf-8") as f:
            text = f.read()
        return text, (tomllib.loads(text) if tomllib else None)

    def test_all_good(self):
        os.makedirs(os.path.join(self.clones, "reviewer-codex")); os.makedirs(os.path.join(self.clones, "research"))
        os.makedirs(self.codex_home)
        with open(self.profile, "w") as f:
            f.write('approval_policy = "on-request"\n[tui.model_availability_nux]\n"gpt-x" = 1\n')
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(d["agent"], "codex"); self.assertEqual(d["version"], "0.174.0")
        self.assertEqual(d["binary"], os.path.join(self.bin, "codex"))   # the one checked: the one to launch
        self.assertEqual(d["profile_file"], self.profile)
        text, t = self.load()
        self.assertNotIn("gpt-x", text)   # always rewritten
        self.assertIn('default_permissions = "my-herdr-read"', text)
        self.assertIn('approval_policy = "never"', text)
        self.assertIn('web_search = "disabled"', text)
        # The notify program of the user's config.toml would run outside the sandbox: an empty list stops it.
        self.assertIn("\nnotify = []\n", text)
        self.assertLess(text.index("notify = []"), text.index("\n["), "a top-level key goes before the first table")
        if t is None:
            self.skipTest("no tomllib/tomli: only the text was checked")
        self.assertEqual(t["default_permissions"], "my-herdr-read")
        self.assertEqual(t["approval_policy"], "never")
        self.assertEqual(t["web_search"], "disabled")
        self.assertEqual(t["notify"], [])
        self.assertEqual(t["shell_environment_policy"], {"inherit": "core"})
        self.assertEqual(t["features"], {k: False for k in (
            "apps", "plugins", "image_generation", "multi_agent", "browser_use", "computer_use",
            "in_app_browser", "goals")})
        fs = t["permissions"]["my-herdr-read"]["filesystem"]
        self.assertEqual(fs[":minimal"], "read")
        self.assertEqual(fs[self.bin], "read")   # the package folder: here, where the fake codex is
        self.assertEqual(fs[":workspace_roots"], {".": "read", "**/*.env": "deny", "**/.env.*": "deny",
                                                  "**/*.pem": "deny", "**/*.key": "deny", "**/id_*": "deny"})
        # No glob_scan_max_depth: with it, a denied file deeper than that could be read.
        self.assertEqual(set(fs), {":minimal", self.bin, ":workspace_roots"})
        self.assertEqual(t["permissions"]["my-herdr-read"]["network"], {"enabled": False})
        self.assertEqual(set(t["permissions"]), {"my-herdr-read"})
        # One untrusted entry per clone (the parent's entry does not cover them) and nothing trusted.
        self.assertEqual(t["projects"], {p: {"trust_level": "untrusted"} for p in (
            self.clones, os.path.join(self.clones, "research"), os.path.join(self.clones, "reviewer-codex"))})

    def test_search(self):
        r, d = self.probe("--search")
        self.assertEqual(r.returncode, 0, r.stderr)
        text, _ = self.load()
        self.assertIn('web_search = "live"', text)
        self.assertNotIn('"disabled"', text)

    def test_default_clones_folder_and_codex_home(self):
        other = os.path.join(self.tmp, "codex-other"); os.makedirs(other)
        r, d = self.probe(CODEX_HOME=other)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(d["profile_file"], os.path.join(other, "my-herdr.config.toml"))
        with open(d["profile_file"], encoding="utf-8") as f:
            self.assertIn("[projects." + json.dumps(self.clones) + "]", f.read())
        self.assertFalse(os.path.exists(self.profile))

    def test_package_folder_of_an_npm_install(self):
        pkg = os.path.join(self.tmp, "lib", "node_modules", "@openai", "codex")
        os.makedirs(os.path.join(pkg, "bin"))
        os.rename(os.path.join(self.bin, "codex"), os.path.join(pkg, "bin", "codex.js"))
        os.symlink(os.path.join(pkg, "bin", "codex.js"), os.path.join(self.bin, "codex"))
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        text, _ = self.load()
        self.assertIn(json.dumps(pkg) + ' = "read"', text)

    def test_a_package_folder_that_would_expose_the_home_folder_is_refused(self):
        os.remove(os.path.join(self.bin, "codex"))
        executable(os.path.join(self.home, "codex"), FAKE_CODEX.format(python=sys.executable, log=self.log))
        r, d = self.probe(path=self.home + os.pathsep + "/usr/bin" + os.pathsep + "/bin")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("package folder", d["why"])
        self.assertFalse(os.path.exists(self.profile))

    def test_a_path_toml_cannot_hold_is_refused(self):
        odd = os.path.join(self.tmp, "odd\nhome"); os.makedirs(odd)
        r, d = self.probe(home=odd)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("path", d["why"])

    def test_there_is_no_option_for_another_clones_folder(self):
        r, d = self.probe("--clones", self.clones)
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_one_writer_at_a_time(self):
        # While another probe holds the lock, this one neither lists the clones nor writes.
        import fcntl
        os.makedirs(self.codex_home)
        with open(self.profile + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            p = subprocess.Popen([sys.executable, "-I", PROBE, "codex", "--json"], env=self.env(),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(timeout=1.5)
            self.assertFalse(os.path.exists(self.profile))
            os.makedirs(os.path.join(self.clones, "late"))   # a clone made meanwhile is in the file
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, err)
        with open(self.profile, encoding="utf-8") as f:
            self.assertIn("[projects.%s]" % json.dumps(os.path.join(self.clones, "late")), f.read())


class TestMcpServers(ProbeBase):
    LIST = 'mcp list --json'
    WITH = ('-p my-herdr -c default_permissions="my-herdr-read" -c approval_policy="never" -c notify=[] -c web_search="%s" '
            'mcp list --json')

    def mcp_calls(self):
        return [c for c in self.calls() if c.endswith(self.LIST)]

    def test_none_configured(self):
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        # Asked once, with the profile and the launch settings: nothing is on, nothing is named.
        self.assertEqual(self.mcp_calls(), [self.WITH % "disabled"])
        with open(self.profile, encoding="utf-8") as f:
            self.assertNotIn("mcp_servers", f.read())
        os.remove(self.log)
        r, d = self.probe("--search")
        self.assertEqual(self.mcp_calls(), [self.WITH % "live"])

    def test_the_servers_still_on_are_switched_off_by_name(self):
        r, d = self.probe(mode="mcp")
        self.assertEqual(r.returncode, 0, r.stderr)
        # Asked, named, asked again: Codex decides, no TOML is read (any Python, any source of servers).
        self.assertEqual(self.mcp_calls(), [self.WITH % "disabled"] * 2)
        with open(self.profile, encoding="utf-8") as f:
            text = f.read()
        for name in ('"demo"', '"odd name"'):
            self.assertIn("[mcp_servers.%s]\nenabled = false\n" % name, text)
        # One already off is left alone, and a plugin's server is never named (an entry without its transport
        # breaks Codex's config): it is gone with plugins = false.
        self.assertNotIn("already-off", text)
        self.assertNotIn("from-plugin", text)
        if tomllib:
            self.assertEqual(tomllib.loads(text)["mcp_servers"], {n: {"enabled": False} for n in ("demo", "odd name")})
        self.assertNotEqual(self.calls("sandbox"), [])

    def test_a_server_that_stays_on_is_not_a_go(self):
        r, d = self.probe(mode="mcp-stuck")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(d["why"], "MCP servers stay on with the profile (they run outside the sandbox): demo, odd name")
        self.assertEqual(self.calls("sandbox"), [])

    def test_servers_that_cannot_be_listed_are_not_a_go(self):
        for mode in ("mcp-broken", "mcp-garbage"):
            r, d = self.probe(mode=mode)
            self.assertEqual(r.returncode, 3, (mode, r.stderr))
            self.assertIn("cannot list Codex's MCP servers", d["why"])
        self.assertEqual(self.calls("sandbox"), [])

class TestSelfCheck(ProbeBase):
    def scripts(self):
        calls = self.calls("sandbox")
        workspaces = set()
        for c in calls:
            self.assertTrue(c.startswith("sandbox -p my-herdr -P my-herdr-read -C "), c)
            workspaces.add(c.split(" -C ", 1)[1].split(" -- ", 1)[0])
            self.assertIn(" -- sh -c ", c)
        self.assertEqual(len(workspaces), 1)
        self.assertFalse(os.path.exists(workspaces.pop()))   # the temporary folders are removed
        return [c.split(" -- sh -c ", 1)[1] for c in calls]

    def test_it_really_runs_the_sandbox_with_the_profile(self):
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        s = self.scripts()
        self.assertEqual(s[:5], ["cat ok.txt", "command -v curl", "cat secret.env", "cat a/b/c/d/e/secret.env",
                                 "grep -r FAKE ."])
        self.assertTrue(s[5].startswith("cat /"), s[5])
        # What is the user's must not even be seen: only "test -e", nothing is read.
        self.assertEqual(s[6], "test -e " + os.path.join(self.home, ".gitconfig"))
        self.assertEqual(s[7], "test -e " + self.profile)
        self.assertEqual(s[8:], ["echo x > w.txt", "curl -sS -m 5 https://example.com"])
        # The folder holds the allowed file and the denied names: a bare .env and a deep one too.
        self.assertEqual(self.calls("files")[0], "files .env a/b/c/d/e/secret.env ok.txt secret.env")

    def test_every_known_file_of_the_user_is_tried(self):
        os.makedirs(os.path.join(self.home, ".ssh")); os.makedirs(os.path.join(self.codex_home, "sessions"))
        for name in ("config.toml", "auth.json"):
            with open(os.path.join(self.codex_home, name), "w") as f:
                f.write("")
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        s = self.scripts()
        self.assertEqual(s[6], " || ".join("test -e " + os.path.join(self.home, n) for n in (".gitconfig", ".ssh")))
        self.assertEqual(s[7], " || ".join("test -e " + os.path.join(self.codex_home, n) for n in (
            "sessions", "config.toml", "auth.json", "my-herdr.config.toml")))

    def test_a_home_folder_with_no_known_file(self):
        os.remove(os.path.join(self.home, ".gitconfig"))
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.scripts()), 9)

    def fails(self, mode, which, **kw):
        r, d = self.probe(mode=mode, **kw)
        self.assertEqual(r.returncode, 3, (mode, r.stdout, r.stderr))
        self.assertTrue(d["why"].startswith("sandbox self-check failed: " + which), d["why"])
        self.assertNotIn("fake-", r.stdout + r.stderr)   # the reason never carries the fake value
        for c in self.calls("sandbox")[:1]:
            self.assertFalse(os.path.exists(c.split(" -C ", 1)[1].split(" -- ", 1)[0]))

    def test_nothing_can_be_read(self):
        self.fails("broken", "allowed read")

    def test_denied_read_succeeds(self):
        self.fails("read", "denied read (")

    def test_deep_denied_read_succeeds(self):
        self.fails("deep", "denied read, deep")

    def test_denied_file_found_by_a_search(self):
        self.fails("search", "denied search")

    def test_read_outside_the_folder_succeeds(self):
        self.fails("outside", "outside read")

    def test_the_home_folder_is_visible(self):
        self.fails("home", "home folder")

    def test_the_codex_folder_is_visible(self):
        self.fails("codexhome", "codex home")

    def test_write_succeeds(self):
        self.fails("write", "write")

    def test_network_succeeds(self):
        self.fails("network", "network")

    def test_fake_value_echoed_by_a_command_that_fails(self):
        self.fails("echo", "denied read (")

    def test_a_command_not_found_inside_is_never_a_pass(self):
        self.fails("127", "cannot verify denied read (exit 127)")

    def test_no_curl_inside_the_sandbox(self):
        self.fails("nocurl", "cannot verify network (no curl inside the sandbox)")

    def test_no_curl_on_this_machine(self):
        self.fails("good", "cannot verify network (curl is not installed)", path=self.bin)
        self.assertEqual(self.calls("sandbox"), [])

    def test_a_network_failure_that_is_not_a_refusal(self):
        self.fails("offline", "cannot verify network (exit 28)")


class TestSkillBundle(ProbeBase):
    """A Codex reviewer in any repo can open the my-tests skill (SKILL.md and its references)
    and nothing else of the user's."""

    def roots(self):
        with open(self.profile, encoding="utf-8") as f:
            text = f.read()
        if tomllib is None:
            self.skipTest("no tomllib/tomli: cannot read the profile's read roots")
        fs = tomllib.loads(text)["permissions"]["my-herdr-read"]["filesystem"]
        return {k: v for k, v in fs.items() if k not in (":minimal", self.bin, ":workspace_roots")}

    def skill_reads(self):
        return [c for c in self.calls("sandbox") if "SKILL.md" in c]

    def test_the_linked_bundle_is_opened_and_read_from_inside(self):
        # Codex shows the model $CODEX_HOME/skills/my-tests/SKILL.md; on Linux the sandbox only shows a link's
        # target at the link's own path, and a sandbox that grants by folder (MXC) may need the target itself.
        link, bundle = self.install_skill()
        r, d = self.probe()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.roots(), {link: "read"})   # the target only on Windows (TestSkillRoots)
        self.assertNotIn("skill", r.stderr)
        # The self-check opens it from inside, by the path Codex shows.
        reads = self.skill_reads()
        self.assertEqual(len(reads), 1, reads)
        self.assertTrue(reads[0].endswith(" -- sh -c cat " + shlex.quote(os.path.join(link, "SKILL.md"))), reads[0])

    def test_a_self_check_that_fails_only_with_the_skill_goes_on_without_it(self):
        self.install_skill()
        r, d = self.probe(mode="skillhome")
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertEqual(self.roots(), {})   # the profile the child gets does not open the skill
        self.assertIn("warning", r.stderr)
        self.assertIn("my-tests skill", r.stderr)
        self.assertIn("home folder", r.stderr)   # why it was dropped

    def test_a_self_check_that_fails_without_the_skill_too_is_not_a_go(self):
        self.install_skill()
        r, d = self.probe(mode="home")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertTrue(d["why"].startswith("sandbox self-check failed: home folder"), d["why"])

    def test_a_sandbox_that_cannot_read_it_warns_and_goes_on(self):
        self.install_skill()
        for mode in ("noskill", "skillother"):   # refused, or exit 0 without the skill's text
            r, d = self.probe(mode=mode)
            self.assertEqual(r.returncode, 0, (mode, r.stderr))
            self.assertIn("warning", r.stderr)
            self.assertIn("cannot read the my-tests skill", r.stderr)


class TestSkillRoots(unittest.TestCase):
    """skill_roots in-process, on every platform (a symlink on POSIX, a junction on native Windows): which
    folders of the my-tests skill bundle the profile opens, and when it is left out."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(REPO, "scripts"))
        import agent_probe
        cls.ap = agent_probe

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="probe-skill-"))
        self.addCleanup(rmtree, self.tmp)
        self.home = os.path.join(self.tmp, "home"); os.makedirs(self.home)
        self.codex_home = os.path.join(self.home, ".codex"); os.makedirs(self.codex_home)
        env = mock.patch.dict(os.environ, home_env(self.home), clear=True)
        env.start(); self.addCleanup(env.stop)
        self.bundle = os.path.join(self.tmp, "repo", "claude", "skills", "my-tests")
        os.makedirs(os.path.join(self.bundle, "references"))
        with open(os.path.join(self.bundle, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: my-tests\n---\n")

    @staticmethod
    def link(target, link):
        """A folder link as link.sh / link.ps1 make it: a symlink, a junction on native Windows."""
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(target, link)
        else:
            os.symlink(target, link)

    def skill(self, target=None, codex_home=None):
        """Installs the skill in codex_home (a link to target, or a plain copy of the bundle with target=False)."""
        skills = os.path.join(codex_home or self.codex_home, "skills"); os.makedirs(skills, exist_ok=True)
        dest = os.path.join(skills, "my-tests")
        if target is False:
            shutil.copytree(self.bundle, dest)
        else:
            self.link(target or self.bundle, dest)
        return dest

    def roots(self, codex_home=None):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            roots = self.ap.skill_roots(codex_home or self.codex_home, windows=os.name == "nt")
        return roots, err.getvalue()

    def test_a_linked_bundle_opens_the_path_codex_shows_and_on_windows_its_target(self):
        # On Linux the sandbox shows a link's target only at the link's own path, and the target would show
        # where the checkout is (and could make a folder of HOME_NAMES exist inside); MXC may grant by real
        # folder, so on Windows the target goes too.
        link = self.skill()
        self.assertEqual(self.roots(), ([link, self.bundle] if os.name == "nt" else [link], ""))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.ap.skill_roots(self.codex_home, windows=False), [link])
            self.assertEqual(self.ap.skill_roots(self.codex_home, windows=True), [link, self.bundle])

    def test_a_linked_codex_folder_gives_the_path_codex_resolves(self):
        # Codex resolves CODEX_HOME before it shows the model the skills folder: ~/.codex -> ~/dotfiles/codex
        # gives .../dotfiles/codex/skills/my-tests, the path that must be opened and checked.
        real = os.path.join(self.home, "dotfiles", "codex"); os.makedirs(real)
        os.rmdir(self.codex_home); self.link(real, self.codex_home)
        self.skill()
        roots, err = self.roots()
        self.assertEqual(roots[0], os.path.join(real, "skills", "my-tests"), roots)
        self.assertEqual(err, "")

    def test_a_plain_copy_is_one_root(self):
        dest = self.skill(target=False)
        self.assertEqual(self.roots(), ([dest], ""))

    def test_not_installed_is_nothing_and_says_nothing(self):
        self.assertEqual(self.roots(), ([], ""))

    def test_a_folder_with_no_skill_file_is_left_out_with_a_warning(self):
        empty = os.path.join(self.tmp, "empty"); os.makedirs(empty)
        self.skill(target=empty)
        roots, err = self.roots()
        self.assertEqual(roots, [])
        self.assertIn("warning", err); self.assertIn("my-tests skill", err); self.assertIn("no SKILL.md", err)

    def test_a_target_that_would_expose_the_home_folder_is_left_out(self):
        with open(os.path.join(self.home, "SKILL.md"), "w") as f:
            f.write("name: my-tests\n")
        self.skill(target=self.home)
        roots, err = self.roots()
        self.assertEqual(roots, [])
        self.assertIn("would expose", err)

    def test_a_target_that_would_expose_codex_s_folder_is_left_out(self):
        # CODEX_HOME outside the home folder: only the second guard tells it apart.
        other = os.path.join(self.tmp, "codex-other"); os.makedirs(other)
        with open(os.path.join(other, "SKILL.md"), "w") as f:
            f.write("name: my-tests\n")
        self.skill(target=other, codex_home=other)
        roots, err = self.roots(codex_home=other)
        self.assertEqual(roots, [])
        self.assertIn("would expose " + other, err)


@posix_only("npm's links and #!/usr/bin/env scripts are the POSIX layout (native Windows: TestWindowsPieces)")
class TestNodeScript(unittest.TestCase):
    """npm's codex is codex.js with "#!/usr/bin/env node". hc run starts the child with the core's
    environment, whose PATH may have no node (nvm adds it only in interactive shells): the probe gives node
    by its absolute path, so the core's PATH does not matter."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(REPO, "scripts"))
        import agent_probe
        cls.ap = agent_probe

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="probe-node-"))
        self.addCleanup(rmtree, self.tmp)
        # nvm's layout: bin/node, bin/codex -> ../lib/node_modules/@openai/codex/bin/codex.js
        self.bin = os.path.join(self.tmp, "nvm", "bin")
        self.pkg = os.path.join(self.tmp, "nvm", "lib", "node_modules", "@openai", "codex")
        os.makedirs(self.bin)
        os.makedirs(os.path.join(self.pkg, "bin"))
        self.js = os.path.join(self.pkg, "bin", "codex.js")
        with open(self.js, "w") as f:
            f.write("#!/usr/bin/env node\n")
        os.chmod(self.js, 0o755)
        self.codex = os.path.join(self.bin, "codex")
        os.symlink(os.path.relpath(self.js, self.bin), self.codex)
        # A fake node: prints the script and arguments it was given.
        self.node = os.path.join(self.bin, "node")
        with open(self.node, "w") as f:
            f.write("#!%s\nimport sys\nprint(' '.join(sys.argv[1:]))\n" % sys.executable)
        os.chmod(self.node, 0o755)
        old = os.environ.get("PATH")
        self.addCleanup(lambda: os.environ.__setitem__("PATH", old) if old is not None else os.environ.pop("PATH", None))

    def test_node_is_given_by_its_absolute_path_and_runs_without_node_on_the_core_path(self):
        os.environ["PATH"] = self.bin + os.pathsep + "/usr/bin" + os.pathsep + "/bin"
        cmd = self.ap.launch_command(self.codex, self.pkg)
        self.assertEqual(cmd, [self.node, self.js])
        core = home_env(self.tmp, {"PATH": "/usr/bin:/bin"})   # the core's PATH: no nvm folder
        r = subprocess.run(cmd + ["--version"], env=core, capture_output=True, text=True, timeout=30)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, self.js + " --version"))

    def test_no_node_on_the_path_is_not_a_go(self):
        os.environ["PATH"] = os.path.join(self.tmp, "empty")
        with self.assertRaises(self.ap.NotUsable) as e:
            self.ap.launch_command(self.codex, self.pkg)
        self.assertIn("cannot find node", str(e.exception))

    def test_a_native_binary_or_an_absolute_shebang_runs_as_it_is(self):
        os.environ["PATH"] = self.bin
        native = os.path.join(self.tmp, "codex-native")
        with open(native, "wb") as f:
            f.write(b"\x7fELF\x02\x01")
        self.assertEqual(self.ap.launch_command(native, self.tmp), [native])
        with open(self.js, "w") as f:
            f.write("#!/usr/local/bin/node\n")
        self.assertEqual(self.ap.launch_command(self.codex, self.pkg), [self.codex])


class TestWindowsPieces(unittest.TestCase):
    """The native Windows parts, as functions (windows=True), on any platform: no Codex is run. The real
    MXC sandbox is checked by running the probe on Windows."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(REPO, "scripts"))
        import agent_probe
        cls.ap = agent_probe

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="probe-win-"))
        self.addCleanup(rmtree, self.tmp)
        # npm's layout on Windows: the shim next to node_modules, no link between them.
        self.npm = os.path.join(self.tmp, "AppData", "Roaming", "npm")
        self.pkg = os.path.join(self.npm, "node_modules", "@openai", "codex")
        os.makedirs(os.path.join(self.pkg, "bin"))
        with open(os.path.join(self.pkg, "bin", "codex.js"), "w") as f:
            f.write("")
        self.shim = os.path.join(self.npm, "codex.CMD")
        with open(self.shim, "w") as f:
            f.write("@ECHO off\n")

    def test_package_root_of_the_npm_shim_is_the_package_not_the_npm_folder(self):
        self.assertEqual(self.ap.package_root(self.shim, windows=True), self.pkg)
        os.remove(os.path.join(self.pkg, "bin", "codex.js"))
        with self.assertRaises(self.ap.NotUsable) as e:
            self.ap.package_root(self.shim, windows=True)
        self.assertIn("npm shim", str(e.exception))

    def test_a_shim_is_only_special_on_windows(self):
        self.assertEqual(self.ap.package_root(self.shim, windows=False), self.npm)
        self.assertEqual(self.ap.launch_command(self.shim, self.npm, windows=False), [self.shim])

    def test_the_shim_is_replaced_by_node_and_codex_js(self):
        # cmd.exe would cut the multi-line brief at its first line break: node runs codex.js as the shim does,
        # with the node next to the shim first.
        node = os.path.join(self.npm, "node.exe")
        with open(node, "w") as f:
            f.write("")
        self.assertEqual(self.ap.launch_command(self.shim, self.pkg, windows=True),
                         [node, os.path.join(self.pkg, "bin", "codex.js")])
        os.remove(node)
        # Without one next to the shim: the PATH's (a fake node.exe, so it does not depend on this machine).
        bin_ = os.path.join(self.tmp, "nodebin"); os.makedirs(bin_)
        with open(os.path.join(bin_, "node.exe"), "w") as f:
            f.write("")
        old_path, old_ext = os.environ.get("PATH"), os.environ.get("PATHEXT")
        try:
            os.environ["PATH"], os.environ["PATHEXT"] = bin_, ".COM;.EXE;.BAT;.CMD"
            cmd = self.ap.launch_command(self.shim, self.pkg, windows=True)
        finally:
            for k, v in (("PATH", old_path), ("PATHEXT", old_ext)):
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual([os.path.normcase(c) for c in cmd],
                         [os.path.normcase(os.path.join(bin_, "node.exe")), os.path.normcase(os.path.join(self.pkg, "bin", "codex.js"))])
        exe = os.path.join(self.tmp, "codex.exe")
        self.assertEqual(self.ap.launch_command(exe, self.tmp, windows=True), [exe])

    def test_profile_uses_mxc_only_on_windows(self):
        win = self.ap.render(self.pkg, os.path.join(self.tmp, "agents"), False, ["demo"], windows=True)
        posix = self.ap.render(self.pkg, os.path.join(self.tmp, "agents"), False, ["demo"], windows=False)
        self.assertIn('\n[windows]\nsandbox = "mxc"\n', win)
        self.assertNotIn("[windows]", posix)
        self.assertEqual(win.replace('\n[windows]\nsandbox = "mxc"\n', ""), posix)
        self.assertIn("goals = false\n\n[permissions.my-herdr-read.filesystem]", posix)   # Linux output unchanged
        if tomllib:
            t = tomllib.loads(win)
            self.assertEqual(t["windows"], {"sandbox": "mxc"})
            self.assertEqual(t["permissions"]["my-herdr-read"]["filesystem"][self.pkg], "read")
        self.assertEqual(self.ap.overrides(False, windows=True)[-1], 'windows.sandbox="mxc"')
        self.assertNotIn('windows.sandbox="mxc"', self.ap.overrides(False, windows=False))

    def test_the_skill_read_roots_hold_a_windows_path(self):
        skill = r"C:\Users\a b\.codex\skills\my-tests"
        target = r"C:\Users\a b\my-herdr\claude\skills\my-tests"
        text = self.ap.render(self.pkg, os.path.join(self.tmp, "agents"), False, windows=True, skills=[skill, target])
        if tomllib is None:
            self.skipTest("no tomllib/tomli: cannot parse the profile")
        fs = tomllib.loads(text)["permissions"]["my-herdr-read"]["filesystem"]
        self.assertEqual((fs[skill], fs[target]), ("read", "read"))

    def test_the_windows_skill_read_carries_no_quotes_or_spaces(self):
        import base64
        md = r"C:\Users\o'brien x\.codex\skills\my-tests\SKILL.md"
        argv = self.ap.skill_read(md, windows=True)
        self.assertEqual(argv[0], "powershell.exe")
        for a in argv:
            self.assertFalse(set(a) & set(" \"'"), a)
        script = base64.b64decode(argv[-1]).decode("utf-16-le")
        self.assertIn(self.ap.ps_str(md), script)
        self.assertEqual(self.ap.skill_read("/h/.codex/skills/my-tests/SKILL.md", windows=False),
                         ["sh", "-c", "cat /h/.codex/skills/my-tests/SKILL.md"])

    def test_the_folders_on_the_way_include_those_around_the_skill(self):
        # Under MXC, granting the skill (or its junction) must not let the child list the folders
        # on the way to it; dirname covers a target outside the home folder (a Dev Drive), where between is [].
        home = os.path.join(self.tmp, "home")
        link = os.path.join(home, ".codex", "skills", "my-tests")
        target = os.path.join(home, "my-herdr", "claude", "skills", "my-tests")
        outside = os.path.join(self.tmp, "dev", "my-herdr", "claude", "skills", "my-tests")
        ours = os.path.join(home, ".cache", "my-herdr")
        for d in (link, target, outside, os.path.join(ours, "briefs")):
            os.makedirs(d)
        chain = self.ap.folders_on_the_way(home, os.path.join(self.tmp, "pkg"), os.path.join(self.tmp, "ws"), None,
                                           ours, [link, target, outside])
        for d in (os.path.join(home, ".codex"), os.path.join(home, ".codex", "skills"), os.path.join(home, "my-herdr"),
                  os.path.join(home, "my-herdr", "claude"), os.path.join(home, "my-herdr", "claude", "skills"),
                  os.path.dirname(outside), os.path.join(ours, "briefs")):
            self.assertIn(d, chain)
        for granted in (link, target, outside):
            self.assertNotIn(granted, chain)
        self.assertEqual(len(chain), len(set(map(os.path.normcase, chain))))

    def test_powershell_strings_double_every_single_quote(self):
        # PowerShell also ends a single-quoted string at a typographic quote (‘ ’ ‚ ‛).
        self.assertEqual(self.ap.ps_str("O'Brien"), "'O''Brien'")
        self.assertEqual(self.ap.ps_str("O’Brien ‘x‚‛"), "'O’’Brien ‘‘x‚‚‛‛'")

    def test_windows_checks_carry_no_quotes_or_spaces_in_any_argument(self):
        import base64
        ws = os.path.join(self.tmp, "my folder's ws")
        allowed, curl, checks = self.ap.windows_checks(
            ws, os.path.join(ws, "ok.txt"), "a/b/c/d/e/secret.env", os.path.join(self.tmp, "out", "outside.txt"),
            [os.path.join(self.tmp, ".gitconfig")], [os.path.join(self.tmp, ".codex", "auth.json")], self.tmp,
            os.path.join(self.tmp, ".codex"), [os.path.join(self.tmp, "AppData")],
            os.path.join(self.tmp, ".cache", "my-herdr", "probe-x", "decoy.txt"))
        # The user's condition for the MXC limit: the folders on the way cannot be listed, and a decoy in a
        # folder of ours cannot be read by its known path.
        self.assertEqual([c[0] for c in checks], ["denied read", "denied read, deep", "denied search", "outside read",
                                                  "home folder", "codex home", "folders on the way", "decoy read",
                                                  "write", "network"])
        chain = base64.b64decode(dict((c[0], c[1]) for c in checks)["folders on the way"][5]).decode("utf-16-le")
        self.assertIn("GetFileSystemEntries", chain)
        self.assertIn(os.path.join(self.tmp, "AppData"), chain)
        self.assertEqual(curl, ["curl.exe", "--version"])
        for argv in [allowed] + [c[1] for c in checks]:
            for a in argv:
                self.assertFalse(set(a) & set(" \"'\t\n"), a)
        for which, argv, refused, says in checks:
            if which == "network":
                self.assertEqual((argv, refused, says), (["curl.exe", "-sS", "-m", "5", "https://example.com"], (6, 7), None))
                continue
            # exit 1 alone is not a refusal: the "access denied" marker must come out too.
            self.assertEqual((argv[:5], refused, says), (["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
                                                          "-EncodedCommand"], (1,), self.ap.DENIED))
            script = base64.b64decode(argv[5]).decode("utf-16-le")
            self.assertTrue(script.startswith(self.ap.PS_PRELUDE))
            if which in ("denied read", "denied search", "write"):
                self.assertIn("'" + ws.replace("'", "''"), script)   # a PowerShell string: ' doubled
        script = base64.b64decode(allowed[5]).decode("utf-16-le")
        self.assertIn("ReadAllText('%s')" % os.path.join(ws, "ok.txt").replace("'", "''"), script)

    def test_folders_between_home_and_a_path(self):
        home = os.path.join(self.tmp, "home")
        self.assertEqual(self.ap.between(home, os.path.join(home, "a", "b", "c")),
                         [os.path.join(home, "a"), os.path.join(home, "a", "b")])
        self.assertEqual(self.ap.between(home, os.path.join(home, "a")), [])
        self.assertEqual(self.ap.between(home, os.path.join(self.tmp, "elsewhere", "x")), [])

    def test_programs_are_never_taken_from_the_current_folder(self):
        # shutil.which tries the current folder first on Windows (Python 3.10/3.11); find_program only the
        # PATH's absolute folders.
        here = os.path.join(self.tmp, "here"); os.makedirs(here)
        good = os.path.join(self.tmp, "good"); os.makedirs(good)
        for folder in (here, good):
            path = os.path.join(folder, "node.exe")
            with open(path, "w") as f:
                f.write("")
            os.chmod(path, 0o755)
        old_cwd, old_path, old_ext = os.getcwd(), os.environ.get("PATH"), os.environ.get("PATHEXT")
        try:
            os.chdir(here)
            os.environ["PATHEXT"] = ".COM;.EXE;.BAT;.CMD"
            os.environ["PATH"] = os.pathsep.join([".", "here", good])
            found = self.ap.find_program("node", windows=True)   # node.EXE: PATHEXT's spelling
            self.assertEqual(os.path.normcase(found), os.path.normcase(os.path.join(good, "node.exe")))
            self.assertEqual(self.ap.find_program("node.exe", windows=False), os.path.join(good, "node.exe"))
            os.environ["PATH"] = "."
            self.assertIsNone(self.ap.find_program("node", windows=True))
            if os.name == "nt":   # \here: drive-relative, absolute for Python 3.10/3.11 on Windows
                os.environ["PATH"] = os.path.splitdrive(here)[1]
                self.assertIsNone(self.ap.find_program("node", windows=True))
        finally:
            os.chdir(old_cwd)
            for k, v in (("PATH", old_path), ("PATHEXT", old_ext)):
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_a_node_that_is_a_launcher_script_is_refused(self):
        bin_ = os.path.join(self.tmp, "nodebin"); os.makedirs(bin_)
        with open(os.path.join(bin_, "node.cmd"), "w") as f:
            f.write("@echo off\n")
        old = os.environ.get("PATH")
        try:
            os.environ["PATH"] = bin_
            with self.assertRaises(self.ap.NotUsable) as e:
                self.ap.launch_command(self.shim, self.pkg, windows=True)
            self.assertIn("launcher script", str(e.exception))
        finally:
            os.environ["PATH"] = old


if __name__ == "__main__":
    unittest.main()

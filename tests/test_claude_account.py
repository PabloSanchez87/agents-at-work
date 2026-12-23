"""Tests of the account manager: scripts/claude_account.py and its use in spawn-child.sh and
issue.sh. Temporary HOME with fake profiles (work = ~/.claude, personal = ~/.claude-personal, configured
in ~/.config/my-herdr/second-profile by make_personal) and fake status-line snapshots; hc, gh and sleep are
fakes, as in test_scripts_a3.py: nothing is really launched.
"""
import json, os, subprocess, sys, time, unittest
from unittest import mock
import _home  # noqa: F401  (the decision log and reports.csv off, also when this file runs alone)
from _platform import path_eq, path_in, ENV_ARGV

from test_scripts_a3 import read, write
from test_spawn_b2 import FakeHc
from _marks import slow


class AccountBase(FakeHc):
    def setUp(self):
        super().setUp()
        self.acct = self.copy("claude_account.py")
        self.work_dir = os.path.join(self.home, ".claude")
        self.personal = os.path.join(self.home, ".claude-personal")
        os.makedirs(self.work_dir)

    def make_personal(self, guarded=True):
        prof = self.profile(guarded=guarded)
        os.rename(prof, self.personal)
        self.second_profile()
        return self.personal

    def snap(self, terminal, label, p5, p7, t=None, reset=None, reset7=None, folder="cc", v=4):
        now = int(time.time())
        d = {"v": v, "t": t or now, "terminal": terminal, "lim_5h_pct": p5, "lim_7d_pct": p7,
             "lim_5h_reset": now + 3600 if reset is None else reset,
             "lim_7d_reset": now + 86400 if reset7 is None else reset7}
        if label is not None:
            d["account"] = {"work": "main", "personal": "second"}.get(label, label)   # what the status line writes
        path = os.path.join(self.home, ".cache", "my-herdr", folder, f"{terminal}.json")
        write(path, json.dumps(d))
        return path

    def pick(self, *args, **env):
        r = subprocess.run([*self.pycmd, "-I", self.acct, "pick", *args], env=self.env(**env),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        return r, (r.stdout.split("\n") + [""] * 5)[:5]


class TestLabels(AccountBase):
    """The names a person sees and types; the picks themselves are TestPick's."""

    def test_new_person(self):
        self.new_person(); self.make_personal()
        self.snap("t1", "main", 70, 9)
        self.snap("t2", "second", 10, 40)
        _, (name, cfg, *_, why) = self.pick()     # with less room, and still the main one
        self.assertEqual((name, cfg), ("main", ""))
        self.assertIn("the main account; for the other one, --account=second", why)
        write(self.preferences, "account.pick=usage\n")
        _, (name, cfg, *_, why) = self.pick()
        path_eq(self, (name, cfg), ("second", self.personal))
        self.assertIn("by usage: main 5h 70 %", why)
        self.assertIn(", second 5h 10 %", why)
        r, _ = self.pick("personal")
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "unknown account 'personal' (main or second)"))

    def test_computer_from_before(self):
        self.from_before(os.path.dirname(self.scripts)); self.make_personal()
        self.assertEqual(self.pick()[1][0], "work")
        self.assertEqual(self.pick("personal")[1][0], "personal")
        self.snap("t1", "work", 70, 9)
        self.snap("t2", "personal", 10, 40)
        self.assertEqual(self.pick()[1][0], "personal")     # by usage, as it did
        write(self.preferences, "account.pick=main\n")
        self.assertEqual(self.pick()[1][0], "work")

    def test_a_wrong_choice_is_an_error(self):
        self.make_personal()
        write(self.preferences, "account.pick=both\n")
        r, _ = self.pick()
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "preferences: account.pick is 'both'; it can be main, usage"))

    def test_chosen_label_and_identifier_are_the_same_account(self):
        self.make_personal()
        write(self.preferences, "account.main=office\naccount.second=home\n")
        self.snap("t2", "second", 10, 40)
        for typed in ("home", "second"):
            _, (name, cfg, p5, *_) = self.pick(typed)
            path_eq(self, (name, cfg, p5), ("home", self.personal, "10"), typed)
        for typed in ("office", "main"):
            self.assertEqual(self.pick(typed)[1][:2], ["office", ""], typed)
        r, _ = self.pick("work")
        self.assertIn("unknown account 'work' (office or home)", r.stderr)
        self.assertEqual(self.pick(MY_HERDR_CLAUDE_CONFIG=self.personal)[1][0], "home")

    def test_a_bad_label_is_an_error(self):
        write(self.preferences, "account.main=My Work\n")
        r, _ = self.pick()
        self.assertEqual(r.returncode, 1)
        self.assertIn("account.main is 'My Work'", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_a_snapshot_from_before_is_ignored(self):
        self.make_personal()
        for label in ("work", "personal"):
            path = self.snap(label, label, 95, 95, folder="accounts", v=3)
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            write(path, json.dumps({**d, "account": label}))
        self.assertIn("no usage data per account", self.pick()[1][4])


class TestPick(AccountBase):
    def test_no_cache_falls_back_to_work(self):
        self.make_personal()
        r, (name, cfg, p5, p7, why) = self.pick()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((name, cfg, p5, p7), ("work", "", "", ""))
        self.assertIn("no usage data", why)

    def test_picks_the_account_with_more_room_and_says_how_old(self):
        self.make_personal()
        self.snap("t1", "work", 70, 9)
        self.snap("t2", "personal", 10, 40, t=int(time.time()) - 600)
        r, (name, cfg, p5, p7, why) = self.pick()
        path_eq(self, (name, cfg, p5, p7), ("personal", self.personal, "10", "40"), why)
        self.assertIn("work 5h 70 % · 7d 9 % (0 min ago)", why)
        self.assertIn("personal 5h 10 % · 7d 40 % (10 min ago)", why)
        # The 7-day limit counts too.
        self.snap("t2", "personal", 10, 80)
        self.assertEqual(self.pick()[1][0], "work")

    def test_last_known_usage_per_account_counts(self):
        self.make_personal()
        self.snap("t1", "work", 50, 9)
        self.snap("personal", "personal", 95, 9, folder="accounts")
        self.assertEqual(self.pick()[1][:3], ["work", "", "50"])

    def test_highest_usage_in_force_wins_over_newest_write(self):
        self.make_personal()
        now = int(time.time())
        self.snap("t1", "work", 92, 10, t=now - 100)
        self.snap("t3", "work", 3, 10, t=now)          # an idle session re-rendering old limits
        self.snap("t2", "personal", 30, 10)
        path_eq(self, self.pick()[1][:3], ["personal", self.personal, "30"])
        self.assertEqual(self.pick("work")[1][2], "92")
        # A window that has reset no longer counts.
        self.snap("t1", "work", 92, 10, t=now - 100, reset=now - 1)
        self.assertEqual(self.pick()[1][:3], ["work", "", "3"])

    def test_no_reset_expires_after_5_hours_and_nan_does_not_crash(self):
        now = int(time.time())
        p = self.snap("t1", "work", 95, 10, reset=0, reset7=0, t=now - 6 * 3600)
        self.assertEqual(self.pick("work")[1][2:4], ["", ""])
        self.snap("t1", "work", 95, 10, reset=0, reset7=0, t=now - 60)
        self.assertEqual(self.pick("work")[1][2], "95")
        with open(p, "w") as f:
            f.write('{"v": 4, "account": "main", "lim_5h_pct": NaN, "lim_7d_pct": 5, "lim_5h_reset": NaN}')
        r, out = self.pick()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(out[:4], ["work", "", "", "5"])

    def test_ties_go_to_work_and_unknown_snapshots_are_not_an_account(self):
        self.make_personal()
        self.snap("t1", "work", 30, 5)
        self.snap("t2", "personal", 30, 5)
        self.snap("t9", None, 99, 99)
        self.assertEqual(self.pick()[1][:3], ["work", "", "30"])

    def test_account_without_data_never_beats_one_with_data(self):
        self.make_personal()
        self.snap("t1", "work", 40, 5)
        self.assertEqual(self.pick()[1][:3], ["work", "", "40"])
        self.snap("t1", "work", 95, 5)   # even full: the refusal then applies
        self.assertEqual(self.pick()[1][:3], ["work", "", "95"])

    def test_a_window_without_a_known_pct_is_no_data_for_it(self):
        # fric 6c2bb4: personal's 5h unknown ("?") must not beat work at 0 %, whatever its 7-day usage.
        self.make_personal()
        self.snap("t1", "work", 0, 30)
        self.snap("t2", "personal", None, 5, t=int(time.time()) - 86 * 60)
        r, (name, cfg, p5, p7, why) = self.pick()
        self.assertEqual((r.returncode, name, cfg, p5), (0, "work", "", "0"), r.stderr)
        self.assertIn("personal 5h ? % · 7d 5 %", why)
        # Still better than a full account.
        self.snap("t1", "work", 95, 30)
        self.assertEqual(self.pick()[1][0], "personal")
        # Both with a window unknown: the lower known max, as before.
        self.snap("t1", "work", 20, None)
        self.assertEqual(self.pick()[1][0], "personal")

    def test_full_account_is_not_picked(self):
        self.make_personal()
        self.snap("t1", "work", 92, 10)
        self.snap("t2", "personal", 0, 95)
        self.assertEqual(self.pick()[1][0], "personal")
        self.snap("t2", "personal", 0, 100)
        self.snap("t1", "work", 80, 10)
        self.assertEqual(self.pick()[1][0], "work")

    def test_no_data_for_the_account_uses_the_newest_unknown_snapshot(self):
        self.make_personal()
        self.snap("t9", None, 95, 10)
        self.snap("t2", "personal", 5, 5)
        name, cfg, p5, p7, why = self.pick("work")[1]
        self.assertEqual((name, p5), ("work", "95"))
        self.assertIn("work: no data", why)
        self.assertIn("limits from a session with no account: 5h 95 %", why)

    def test_unguarded_or_missing_personal_is_not_picked_by_usage(self):
        self.snap("t1", "work", 80, 5)
        self.assertEqual(self.pick()[1][0], "work")   # no ~/.claude-personal
        self.make_personal(guarded=False)
        self.snap("t2", "personal", 1, 1)
        name, *_, why = self.pick()[1]
        self.assertEqual(name, "work")
        self.assertIn("personal left out", why)

    def test_guarded_needs_the_hooks_interpreter(self):
        # Hooks calling a Python that does not exist never run.
        prof = self.profile()
        settings = os.path.join(prof, "settings.json")
        with open(settings, encoding="utf-8") as f:
            d = json.load(f)
        scripts = [h["command"].split(" -I ", 1)[1] for h in d["hooks"]["PreToolUse"][0]["hooks"]]

        def guarded(interp):
            for h, s in zip(d["hooks"]["PreToolUse"][0]["hooks"], scripts):
                h["command"] = f"{interp} -I {s}"
            write(settings, json.dumps(d))
            return subprocess.run([*self.pycmd, "-I", self.acct, "guarded", prof], env=self.env(),
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30).returncode

        self.assertEqual(guarded("python3"), 0)                      # a name on the PATH
        self.assertEqual(guarded(f'"{sys.executable}"'), 0)          # an existing file, quoted
        # and unquoted (in sh, as Claude Code runs hooks on Windows too, a bare C:\x\python.exe loses its backslashes)
        self.assertEqual(guarded(sys.executable.replace("\\", "/") if os.name == "nt" else sys.executable), 0)
        for bad in ('"/nonexistent/python.exe"', "/nonexistent/python3", "no-such-python-xyz",
                    '"C:\\Nope\\python.exe"'):
            self.assertEqual(guarded(bad), 1, bad)

    def test_guarded_needs_the_powershell_rule_only_on_native_windows(self):   # no hook reads that tool
        scripts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
        with mock.patch.object(sys, "path", [scripts] + sys.path):
            import claude_account
        prof = self.profile()
        settings = os.path.join(prof, "settings.json")
        with open(settings, encoding="utf-8") as f:
            d = json.load(f)
        with mock.patch.object(claude_account.shutil, "which", return_value="python3"):
            for permissions, windows in (({"deny": ["PowerShell"]}, True), ({"deny": ["Bash(x)"]}, False), ({}, False), (None, False), ([], False),
                                         ({"deny": "PowerShell"}, False), ({"deny": ["PowerShell(git *)"]}, False)):
                write(settings, json.dumps(dict(d, permissions=permissions)))
                for system, want in (("nt", windows), ("posix", True)):
                    with mock.patch.object(claude_account, "on_windows", return_value=system == "nt"):
                        self.assertIs(claude_account.guarded(prof), want, (permissions, system))

    def test_guards_turned_off_by_the_person(self):
        """module.guards=off counts when the profiles say so: our hooks there, and no guard in any of them."""
        def hooks(folder, *names):
            write(os.path.join(folder, "settings.json"), json.dumps({"hooks": {"PreToolUse": [{"hooks": [
                {"type": "command", "command": f'python3 -I "/x/claude/hooks/{n}"'} for n in names]}]}}))

        def guarded(folder):
            r = subprocess.run([*self.pycmd, "-I", self.acct, "guarded", folder], env=self.env(), capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=30)
            said = r.stderr.splitlines()
            self.assertEqual(len(said), 1 if r.returncode == 0 else 0, said)    # accepted without guards: one line
            self.assertTrue(all("module.guards=off" in x and folder in x for x in said), said)
            return r.returncode == 0
        work = os.path.join(self.home, ".claude")
        self.second_profile()
        for folder in (work, self.personal):
            hooks(folder, "herdr_context.py")
        self.assertFalse(guarded(self.personal))                    # nobody asked for it
        write(self.preferences, read(self.preferences) + "module.guards=off\n")
        self.assertTrue(guarded(self.personal))
        self.snap("t1", "work", 80, 5)
        self.snap("t2", "personal", 1, 1)
        self.assertEqual(self.pick()[1][0], "personal")             # and usage may pick it
        hooks(work, "herdr_context.py", "publish_gate.py")          # not confirmed: a guard is still there
        self.assertFalse(guarded(self.personal))
        self.assertEqual(self.pick()[1][0], "work")
        os.remove(os.path.join(work, "settings.json")); os.remove(os.path.join(self.personal, "settings.json"))
        self.assertFalse(guarded(self.personal))                    # nothing of ours installed

    def test_explicit_account_and_folder(self):
        self.snap("t1", "work", 10, 5)
        self.second_profile()
        r, out = self.pick("personal")   # configured, but its folder does not exist
        self.assertEqual(r.returncode, 1)
        path_in(self, f"the second Claude profile {self.personal} does not exist: create it (mkdir), run scripts/link.sh", r.stderr)
        self.assertNotIn("CLAUDE_CONFIG_DIR=", r.stderr)   # never a bare login before the hooks are in
        os.makedirs(self.personal)
        r, (name, cfg, p5, p7, why) = self.pick("personal")
        path_eq(self, (name, cfg), ("personal", self.personal))
        self.assertTrue(why.startswith("--account; personal: no data"), why)
        self.assertEqual(self.pick("work")[1][:3], ["work", "", "10"])
        for bad in ("other", ""):
            r, out = self.pick(bad)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(f"unknown account '{bad}'", r.stderr)
        # MY_HERDR_CLAUDE_CONFIG wins (and keeps its folder), but the account given is still checked.
        other = os.path.join(self.tmp, "third"); os.makedirs(other)
        r, (name, cfg, p5, p7, why) = self.pick("work", MY_HERDR_CLAUDE_CONFIG=other)
        path_eq(self, (name, cfg), ("third", other))
        self.assertIn("MY_HERDR_CLAUDE_CONFIG (wins over --account=work)", why)
        self.assertNotEqual(self.pick("boss", MY_HERDR_CLAUDE_CONFIG=other)[0].returncode, 0)
        self.assertEqual(self.pick(MY_HERDR_CLAUDE_CONFIG=self.personal)[1][0], "personal")


class TestTrust(AccountBase):
    def trust(self, cfg, folder):
        return subprocess.run([*self.pycmd, "-I", self.acct, "trust", cfg, folder], env=self.env(),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)

    def repo(self, name="wt"):
        folder = os.path.join(self.tmp, name); os.makedirs(folder)
        subprocess.run(["git", "init", "-q", folder], check=True, capture_output=True, timeout=60)
        return folder

    def test_adds_only_the_project_entry(self):
        path = os.path.join(self.home, ".claude.json")
        other = {"projects": {"/x": {"hasTrustDialogAccepted": False, "keep": 1}}, "oauthAccount": {"a": "b"},
                 "numStartups": 7, "ñ": "ü"}
        write(path, json.dumps(other)); os.chmod(path, 0o600)
        folder = self.repo()
        r = self.trust("", folder)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        entry = d["projects"].pop(os.path.realpath(folder))
        self.assertIs(entry["hasTrustDialogAccepted"], True)
        self.assertEqual(entry["allowedTools"], [])
        self.assertEqual(d, other)
        if os.name != "nt":   # POSIX permissions: Windows has no mode bits to keep
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertFalse(os.path.exists(path + ".lock"))
        self.assertEqual([n for n in os.listdir(self.home) if n.startswith(".claude.json.")], [])

    def test_a_folder_with_an_accent(self):
        path = os.path.join(self.home, ".claude.json"); write(path, "{}")
        folder = self.repo("José")      # git answers in UTF-8, whatever the code page of Windows
        r = self.trust("", folder)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(path, encoding="utf-8") as f:
            self.assertIn(os.path.realpath(folder), json.load(f)["projects"])

    def test_existing_entry_keeps_its_fields_and_profile_file_is_used(self):
        self.make_personal()
        path = os.path.join(self.personal, ".claude.json")
        folder = self.repo()
        write(path, json.dumps({"projects": {os.path.realpath(folder): {"allowedTools": ["Bash(ls)"], "lastCost": 3}}}))
        self.assertEqual(self.trust(self.personal, folder).returncode, 0)
        with open(path) as f:
            self.assertEqual(json.load(f)["projects"][os.path.realpath(folder)],
                             {"allowedTools": ["Bash(ls)"], "lastCost": 3, "hasTrustDialogAccepted": True})
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude.json")))

    def test_only_the_top_of_a_git_checkout(self):
        path = os.path.join(self.home, ".claude.json"); write(path, "{}")
        plain = os.path.join(self.tmp, "plain"); os.makedirs(plain)
        sub = os.path.join(self.repo(), "sub"); os.makedirs(sub)
        os.makedirs(os.path.join(self.home, ".git"))   # even if ~ looked like a checkout
        for folder in (plain, sub, self.home, "/", os.path.dirname(self.home)):
            r = self.trust("", folder)
            self.assertNotEqual(r.returncode, 0, folder)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
            self.assertIn("not marked as trusted", r.stderr)
        with open(path) as f:
            self.assertEqual(f.read(), "{}")

    def test_writes_through_a_symlink(self):
        target = os.path.join(self.tmp, "dotfiles", "claude.json"); write(target, "{}")
        link = os.path.join(self.home, ".claude.json"); os.symlink(target, link)
        folder = self.repo()
        self.assertEqual(self.trust("", folder).returncode, 0)
        self.assertTrue(os.path.islink(link))
        with open(target) as f:
            self.assertIs(json.load(f)["projects"][os.path.realpath(folder)]["hasTrustDialogAccepted"], True)

    def test_held_lock_means_no_write_and_stale_lock_is_cleared(self):
        path = os.path.join(self.home, ".claude.json"); write(path, "{}")
        folder = self.repo()
        os.mkdir(path + ".lock")
        r = self.trust("", folder)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is held", r.stderr)
        with open(path) as f:
            self.assertEqual(f.read(), "{}")
        self.assertTrue(os.path.isdir(path + ".lock"))   # someone else's: left alone
        old = time.time() - 60
        os.utime(path + ".lock", (old, old))
        self.assertEqual(self.trust("", folder).returncode, 0)
        self.assertFalse(os.path.exists(path + ".lock"))
        with open(path) as f:
            self.assertIn(os.path.realpath(folder), json.load(f)["projects"])

    def test_missing_or_broken_file_is_left_alone(self):
        folder = self.repo()
        r = self.trust("", folder)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not marked as trusted", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude.json")))
        path = os.path.join(self.home, ".claude.json"); write(path, "{broken")
        self.assertNotEqual(self.trust("", folder).returncode, 0)
        with open(path) as f:
            self.assertEqual(f.read(), "{broken")


@slow
class TestDiff(AccountBase):
    """claude_account.py diff: names what only one profile has; never copies anything."""

    def diff(self):
        r = subprocess.run([*self.pycmd, "-I", self.acct, "diff"], env=self.env(), stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_silent_with_a_single_account_or_when_they_match(self):
        write(os.path.join(self.home, ".claude.json"), json.dumps({"mcpServers": {"chrome": {}}}))
        self.assertEqual(self.diff(), "")
        self.make_personal()
        write(os.path.join(self.personal, ".claude.json"), json.dumps({"mcpServers": {"chrome": {}}}))
        self.assertEqual(self.diff(), "")

    def test_reports_mcp_servers_plugins_and_skills_by_name_only(self):
        self.make_personal()
        # The default profile's MCP servers live in ~/.claude.json, the second one's in its own folder.
        write(os.path.join(self.home, ".claude.json"),
              json.dumps({"mcpServers": {"chrome": {"env": {"TOKEN": "s3cret"}}}}))
        write(os.path.join(self.work_dir, "settings.json"),
              json.dumps({"enabledPlugins": {"superpowers@x": True, "off@x": False}}))
        write(os.path.join(self.personal, ".claude.json"), json.dumps({"mcpServers": {"figma": {}}}))
        os.makedirs(os.path.join(self.work_dir, "skills", "find-skills"))
        os.makedirs(os.path.join(self.work_dir, "skills", ".trash"))
        before = open(os.path.join(self.personal, ".claude.json"), encoding="utf-8").read()
        out = self.diff()
        self.assertIn("MCP servers only in work", out)
        self.assertIn(": chrome", out)
        self.assertIn("MCP servers only in personal", out)
        self.assertIn(": figma", out)
        self.assertIn("plugins only in work", out)
        self.assertIn("superpowers@x", out)
        self.assertIn("skills only in work", out)
        self.assertIn("find-skills", out)
        # Plain ASCII dots: a native Python under PowerShell 5.1 turns "…" into mojibake or fails.
        self.assertIn("link.sh and link.ps1", out)
        for absent in ("off@x", ".trash", "s3cret", "TOKEN", "…"):
            self.assertNotIn(absent, out)
        self.assertEqual(open(os.path.join(self.personal, ".claude.json"), encoding="utf-8").read(), before)

    def test_broken_files_do_not_crash(self):
        self.make_personal()
        write(os.path.join(self.home, ".claude.json"), "{not json")
        write(os.path.join(self.personal, "settings.json"), "[1]")
        self.diff()


class TestSpawnChildAccount(AccountBase):
    def setUp(self):
        super().setUp()
        self.script = self.copy("spawn-child.sh")
        self.workdir = os.path.join(self.tmp, "work"); os.makedirs(self.workdir)
        subprocess.run(["git", "init", "-q", self.workdir], check=True, capture_output=True, timeout=60)
        self.brief = os.path.join(self.workdir, "brief.md")
        with open(self.brief, "w") as f:
            f.write("# Brief\nReport with hc send {{PARENT}} hello\n")
        write(os.path.join(self.home, ".claude.json"), "{}")

    def spawn(self, *extra, **env):
        return self.run_sh([self.script, "child", self.workdir, self.brief, "--no-wait", *extra], cwd=self.tmp, **env)

    def trusted(self, path):
        with open(path) as f:
            return json.load(f).get("projects", {}).get(os.path.realpath(self.workdir), {}).get("hasTrustDialogAccepted")

    def test_picked_by_usage_says_why_and_trusts_the_folder(self):
        self.make_personal()
        write(os.path.join(self.personal, ".claude.json"), "{}")
        self.snap("t1", "work", 70, 9)
        self.snap("t2", "personal", 5, 5)
        r = self.spawn()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("account: personal (by usage: work 5h 70 % · 7d 9 % (0 min ago), personal 5h 5 % · 7d 5 % (0 min ago))", r.stdout)
        path_in(self, f"{ENV_ARGV}[CLAUDE_CONFIG_DIR={self.personal}] [claude]", self.hc_lines("run")[0])
        self.assertIs(self.trusted(os.path.join(self.personal, ".claude.json")), True)
        self.assertIsNone(self.trusted(os.path.join(self.home, ".claude.json")))

    def test_work_account_by_flag(self):
        self.make_personal()
        self.snap("t2", "personal", 5, 5)
        r = self.spawn("--account=work")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("account: work (--account; work: no data)", r.stdout)
        self.assertNotIn("CLAUDE_CONFIG_DIR", self.hc_lines("run")[0])
        self.assertIs(self.trusted(os.path.join(self.home, ".claude.json")), True)

    def test_limit_is_the_picked_accounts(self):
        self.make_personal()
        self.snap("t1", "work", 95, 9)
        self.snap("t2", "personal", 20, 5)
        self.assertEqual(self.spawn().returncode, 0)
        r = self.spawn("--account", "work")
        self.assertEqual(r.returncode, 2)
        self.assertIn("5-hour limit of the work account is at 95 %", r.stderr)

    def test_personal_without_hooks_is_refused_unless_force(self):
        self.make_personal(guarded=False)
        r = self.spawn("--account=personal")
        self.assertEqual(r.returncode, 2)
        self.assertIn("is not protected by my-herdr's hooks and rules", r.stderr)
        self.assertEqual(self.hc_lines("run"), [])
        self.assertEqual(self.spawn("--account=personal", "--force").returncode, 0)

    def test_identifier_and_usage_with_chosen_labels(self):
        self.make_personal()
        write(self.preferences, "account.main=office\naccount.second=home\n")
        for typed in ("second", "home"):
            r = self.spawn("--account=" + typed, "--dry-run")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("account: home (--account", r.stdout)
        self.assertIn("[--account=office|home]", self.run_sh([self.script], cwd=self.tmp).stderr)
        r = self.run_sh([self.copy("issue.sh"), "--help"], cwd=self.tmp)
        self.assertIn("--account=office|home: the Claude Code account", r.stdout)
        self.assertNotIn("<main>", r.stdout)

    def test_unknown_or_empty_account(self):
        for bad in ("--account=boss", "--account="):
            r = self.spawn(bad)
            self.assertEqual(r.returncode, 2)
            self.assertIn("unknown account", r.stderr)
        self.assertEqual(self.hc_lines("run"), [])

    def test_7_day_limit_full_refuses(self):
        self.snap("t1", "work", 10, 100)
        r = self.spawn()
        self.assertEqual(r.returncode, 2)
        self.assertIn("7-day limit of the work account is at 100 %", r.stderr)
        self.assertEqual(self.spawn("--force").returncode, 0)

    def test_folder_not_a_checkout_is_not_trusted(self):
        plain = os.path.join(self.tmp, "plain"); os.makedirs(plain)
        r = self.run_sh([self.script, "child", plain, self.brief, "--no-wait"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("only the top folder of a git checkout", r.stderr)
        with open(os.path.join(self.home, ".claude.json")) as f:
            self.assertEqual(f.read(), "{}")

    def test_dry_run_touches_no_profile(self):
        r = self.spawn("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("account: work", r.stdout)
        with open(os.path.join(self.home, ".claude.json")) as f:
            self.assertEqual(f.read(), "{}")


if __name__ == "__main__":
    unittest.main()

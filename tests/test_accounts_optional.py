"""The optional second Claude account: ~/.config/my-herdr/second-profile and share-memory,
`claude_account.py profiles` (also called by link.ps1), the my-claude launcher, link.sh's one-time migration,
its install into both profiles and herdr's + menu entry in programs.json (link.sh adds it, unlink.sh removes
only it). Temporary HOME, app folder and profiles: nothing real is touched.
"""
import json, os, re, shutil, subprocess, sys, unittest
from _platform import path_eq, path_in, SH
from _home import home_env

from test_scripts_a3 import IS_WSL, Base, LinkBase, executable, read, write
from _marks import slow

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENTRY = {"name": "Claude Code (personal)", "icon": "icons/claude.svg", "run": ["my-claude", "personal"]}


class TestProfilesCli(Base):
    def setUp(self):
        super().setUp()
        self.acct = self.copy("claude_account.py")

    def profiles(self, *args):
        return subprocess.run([sys.executable, "-I", self.acct, "profiles", *args], env=self.env(),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)

    def test_single_account(self):
        r = self.profiles()
        self.assertEqual(json.loads(r.stdout), {"main": os.path.join(self.home, ".claude"), "second": None,
                                                "share_memory": False})
        self.assertEqual(self.profiles("work").stdout, os.path.join(self.home, ".claude") + "\n")
        r = self.profiles("personal")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no second Claude profile on this machine (single account)", r.stderr)
        # share-memory alone (no second profile) shares nothing.
        write(os.path.join(self.home, ".config", "my-herdr", "share-memory"), "")
        self.assertIs(json.loads(self.profiles().stdout)["share_memory"], False)
        r = self.profiles("boss")
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown account 'boss' (work)", r.stderr)

    def test_second_profile_with_another_name(self):
        self.second_profile("~/.claude-home\n", share=True)
        home2 = os.path.join(self.home, ".claude-home")
        path_eq(self, json.loads(self.profiles().stdout), {"main": os.path.join(self.home, ".claude"),
                                                              "second": home2, "share_memory": True})
        path_eq(self, self.profiles("personal").stdout, home2 + "\n")   # given even if it does not exist yet
        self.assertEqual(self.profiles("second").stdout, self.profiles("personal").stdout)
        self.assertIn("unknown account 'boss' (work or personal)", self.profiles("boss").stderr)

    def test_the_identifier_needs_no_valid_label(self):
        # link.sh and unlink.sh ask for "second": a wrong label must not hide the profile from them.
        self.second_profile("~/.claude-home\n")
        write(self.preferences, "account.second=A B\n")
        path_eq(self, self.profiles("second").stdout, os.path.join(self.home, ".claude-home") + "\n")
        self.assertIn("account.second is 'A B'", self.profiles("home").stderr)

    def test_both_readers_agree(self):
        """claude_account.second_profile() and statusline.second_profile() read the file the same way."""
        code = ("import sys; sys.path[:0] = sys.argv[1:3]; import claude_account, statusline; "
                "print(repr(claude_account.second_profile())); print(repr(statusline.second_profile()))")
        cases = ("", "\n", "  ~/.claude-x  \n", '"~/.claude-x"\r\n', "﻿~/.claude-x\n", "~/.claude\n",
                 "/abs/folder\nsecond line\n", "rel/folder\n", ".claude-personal\n", "~/.claude/\n", None)
        for text in cases:
            conf = os.path.join(self.home, ".config", "my-herdr", "second-profile")
            if text is None:
                os.remove(conf)
            else:
                write(conf, text)
            r = subprocess.run([sys.executable, "-I", "-c", code, os.path.join(REPO, "scripts"), os.path.join(REPO, "claude")],
                               env=self.env(), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            a, b = r.stdout.splitlines()
            self.assertEqual(a, b, text)
        self.assertEqual(a, "None")


class TestMenu(Base):
    """claude_account.py menu: herdr's + menu entry, on each kind of computer and through its changes."""

    def setUp(self):
        super().setUp()
        self.acct = self.copy("claude_account.py")
        self.file = os.path.join(self.tmp, "app", "programs.json")

    def menu(self, what="add", programs=None):
        if programs is not None:
            write(self.file, json.dumps({"programs": programs}))
        r = subprocess.run([sys.executable, "-I", self.acct, "menu", self.file, what], env=self.env(), timeout=30,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.file, encoding="utf-8") as f:
            return json.load(f)["programs"], r.stderr

    def entry(self, label, who="second"):
        return {**ENTRY, "name": f"Claude Code ({label})", "run": ["my-claude", who]}

    def test_new_person(self):
        self.new_person()
        self.assertEqual(self.menu()[0], {"claude-second": self.entry("second")})
        self.assertEqual(self.menu("remove")[0], {})

    def test_computer_from_before_keeps_its_entry(self):
        self.from_before(os.path.dirname(self.scripts))
        self.assertEqual(self.menu()[0], {"claude-personal": ENTRY})
        self.assertEqual(self.menu(programs={"claude-personal": ENTRY})[0], {"claude-personal": ENTRY})
        self.assertEqual(self.menu("remove")[0], {})

    def test_never_a_second_entry_when_the_computer_stops_being_from_before(self):
        # The same programs.json once the checkout no longer tracks feedback/.
        self.new_person()
        got = self.menu(programs={"claude-personal": ENTRY})[0]
        self.assertEqual(got, {"claude-personal": self.entry("second")})    # and it runs a name that still works
        self.assertEqual(self.menu()[0], got)

    def test_a_new_label_renames_our_entry_and_keeps_the_persons_name(self):
        write(self.preferences, "account.second=home\n")
        self.assertEqual(self.menu(programs={"claude-second": self.entry("second")})[0], {"claude-second": self.entry("home")})
        self.from_before(os.path.dirname(self.scripts))
        write(self.preferences, "account.second=home\n")
        self.assertEqual(self.menu(programs={"claude-personal": ENTRY})[0], {"claude-personal": self.entry("home")})
        mine = {**ENTRY, "name": "My other Claude", "tile": "#123456"}
        self.assertEqual(self.menu(programs={"claude-personal": mine})[0],
                         {"claude-personal": {**mine, "run": ["my-claude", "second"]}})

    def test_an_entry_of_the_persons_own_is_left_alone(self):
        self.new_person()
        theirs = {"claude-second": {"name": "mine", "run": ["claude"]}}
        for what in ("add", "remove"):
            got, err = self.menu(what, programs=theirs)
            self.assertEqual(got, theirs)
            self.assertIn("programs.claude-second does not run my-claude second; leaving it alone", err)


class TestInstallersAskByIdentifier(unittest.TestCase):
    def test_the_second_profile_is_found_whatever_its_label(self):
        # `profiles <label>` fails where the label is another one, and it would skip that profile in silence. install.py
        # asks second_profile(), which knows no label.
        text = read(os.path.join(REPO, "scripts", "link-windows-from-wsl.sh"))
        self.assertIn(" profiles second 2>/dev/null", text)
        self.assertNotRegex(text, r"profiles (personal|work)\b")


@slow
class TestMyClaude(Base):
    def setUp(self):
        super().setUp()
        self.script = self.copy("my-claude.sh")
        executable(os.path.join(self.bin, "claude"), '#!/bin/sh\necho "cfg=${CLAUDE_CONFIG_DIR-unset} args=$*"\n')
        self.work = os.path.join(self.home, ".claude")

    def run_mc(self, *args, **env):
        return self.run_sh([self.script, *args], cwd=self.tmp, **env)

    def guarded_at(self, folder):
        os.rename(self.profile(), folder)

    def test_refusals(self):
        for args in ((), ("boss",)):
            r = self.run_mc(*args)
            self.assertEqual(r.returncode, 2, args)
        self.assertIn("unknown account 'boss'", self.run_mc("boss").stderr)
        r = self.run_mc("personal")   # single account
        self.assertEqual(r.returncode, 2)
        self.assertIn("no second Claude profile on this machine", r.stderr)
        self.second_profile("~/.claude-home\n")
        r = self.run_mc("personal")
        self.assertEqual(r.returncode, 2)
        self.assertIn(f"the second Claude profile {self.home}/.claude-home does not exist: mkdir -p it, run "
                      "scripts/link.sh", r.stderr)
        self.assertNotIn("CLAUDE_CONFIG_DIR=", r.stderr)   # never a bare login before the hooks are in
        os.makedirs(os.path.join(self.home, ".claude-home"))
        r = self.run_mc("personal")
        self.assertEqual(r.returncode, 2)
        self.assertIn("is not protected by my-herdr's hooks and rules", r.stderr)
        os.makedirs(self.work)
        r = self.run_mc("work")
        self.assertEqual(r.returncode, 2)
        self.assertIn(f"{self.work} (work) is not protected by my-herdr's hooks and rules", r.stderr)
        self.assertNotIn("cfg=", r.stdout)
        # Hooks installed but switched off: not guarded.
        os.rmdir(self.work); self.guarded_at(self.work)
        self.assertEqual(self.run_mc("work").returncode, 0)
        settings = os.path.join(self.work, "settings.json")
        with open(settings) as f:
            d = json.load(f)
        write(settings, json.dumps(dict(d, disableAllHooks=True)))
        r = self.run_mc("work")
        self.assertEqual(r.returncode, 2)
        self.assertIn("is not protected by my-herdr's hooks and rules", r.stderr)
        write(settings, json.dumps(dict(d, disableAllHooks=False)))
        self.assertEqual(self.run_mc("work").returncode, 0)

    def test_runs_claude_with_the_profile(self):
        self.guarded_at(self.work)
        r = self.run_mc("work", "--resume", "a b", CLAUDE_CONFIG_DIR="/somewhere/else")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "cfg=unset args=--resume a b\n")
        self.assertEqual(self.run_mc("main").stdout, "cfg=unset args=\n")
        home2 = os.path.join(self.home, ".claude-home")
        self.guarded_at(home2)
        self.second_profile("~/.claude-home\n")
        r = self.run_sh([self.script, "personal", "-c"], cwd=self.tmp, shell=["sh"], MY_HERDR_PYTHON=self.py)
        self.assertEqual(r.returncode, 0, r.stderr)
        path_eq(self, r.stdout, f"cfg={home2} args=-c\n")
        self.assertTrue(os.path.exists(self.mark))   # MY_HERDR_PYTHON is used
        path_eq(self, self.run_mc("second").stdout, f"cfg={home2} args=\n")

    def test_help_shows_the_labels(self):
        write(self.preferences, "account.main=office\naccount.second=home\n")
        r = self.run_mc("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"(?m)^ +office +the default profile")
        self.assertRegex(r.stdout, r"(?m)^ +home +the second profile")
        self.assertNotIn("<main>", r.stdout)


class TestLinkAccounts(LinkBase):
    def setUp(self):
        super().setUp()
        self.conf = os.path.join(self.home, ".config", "my-herdr")
        self.programs = os.path.join(self.app, "programs.json")
        self.personal = os.path.join(self.home, ".claude-personal")
        self.from_before(self.new)

    def link(self):
        r = self.run_script("link.sh", "--add")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def menu(self):
        with open(self.programs, encoding="utf-8") as f:
            return json.load(f)

    def test_single_account_shows_and_links_nothing(self):
        os.makedirs(self.personal)   # there, but not configured nor guarded: ignored
        r = self.link()
        self.assertFalse(os.path.exists(self.programs))
        self.assertFalse(os.path.exists(os.path.join(self.conf, "second-profile")))
        self.assertFalse(os.path.lexists(os.path.join(self.personal, "skills")))
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".claude")))
        self.assertNotIn("wrote:", r.stdout)
        self.assertTrue(os.path.islink(os.path.join(self.claude, "skills", "herdr")))

    def test_migration_only_under_its_conditions_and_once(self):
        # Unguarded ~/.claude-personal: no migration.
        os.makedirs(self.personal)
        self.link()
        self.assertFalse(os.path.exists(os.path.join(self.conf, "second-profile")))
        os.rmdir(self.personal)
        # Guarded and its memory already shared (as the old link.sh left it, which wrote no record): both files, said once.
        os.remove(os.path.join(self.conf, "installed.json"))
        os.rename(self.profile(), self.personal)
        key = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(self.new))   # claude_memory.py's key (not a git checkout)
        src = os.path.join(self.home, ".claude", "projects", key, "memory")
        dst = os.path.join(self.personal, "projects", key, "memory")
        write(os.path.join(src, "a.md"), "work")
        os.makedirs(os.path.dirname(dst)); os.symlink(src, dst)
        r = self.link()
        self.assertIn("wrote: " + os.path.join(self.conf, "second-profile"), r.stdout)
        self.assertIn("wrote: " + os.path.join(self.conf, "share-memory"), r.stdout)
        self.assertEqual(read(os.path.join(self.conf, "second-profile")), "~/.claude-personal\n")
        self.assertEqual(os.readlink(dst), src)   # still shared
        self.assertEqual(self.menu()["programs"]["claude-personal"], ENTRY)
        r = self.link()
        self.assertNotIn("wrote:", r.stdout)       # idempotent
        self.assertNotIn("updated: " + self.programs, r.stdout)

    def test_migration_without_shared_memory_and_respects_an_empty_file(self):
        os.rename(self.profile(), self.personal)
        r = self.link()
        self.assertIn("wrote: " + os.path.join(self.conf, "second-profile"), r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.conf, "share-memory")))
        # The user empties it (single account): never written again, and the + menu entry goes away.
        write(os.path.join(self.conf, "second-profile"), "")
        r = self.link()
        self.assertIn("the former one may still have this checkout's hooks", r.stderr)
        self.assertNotIn("wrote:", r.stdout)
        self.assertEqual(read(os.path.join(self.conf, "second-profile")), "")
        self.assertFalse(os.path.exists(self.programs))      # we had created it for that entry

    def test_a_second_profile_that_was_deleted_is_not_found_again(self):
        """That is for a computer from before it could be written, once. Afterwards, no file is the person's choice too."""
        os.rename(self.profile(), self.personal)
        self.link()
        second = os.path.join(self.conf, "second-profile")
        os.remove(second)
        r = self.link()
        self.assertFalse(os.path.exists(second))
        self.assertNotIn("wrote:", r.stdout)
        self.assertIn("the former one may still have this checkout's hooks", r.stderr)
        self.assertNotIn("second-profile", self.run_script("link.sh", "--add", "--dry-run").stdout)

    def test_installs_into_both_profiles(self):
        home2 = os.path.join(self.home, ".claude-home")
        os.makedirs(home2); os.makedirs(os.path.join(self.home, ".claude"))
        self.second_profile("~/.claude-home\n")
        r = self.link()
        for prof in (self.claude, os.path.join(self.home, ".claude"), home2):
            self.assertTrue(os.path.islink(os.path.join(prof, "skills", "herdr")), prof)
            self.assertIn("new block", read(os.path.join(prof, "CLAUDE.md")), prof)
            self.assertIn(f"{self.new}/claude/hooks/secrets_guard.py", read(os.path.join(prof, "settings.json")), prof)
        self.assertEqual(r.stdout.count("updated: "), 3)
        self.old_guards(self.claude, os.path.join(self.home, ".claude"), home2)
        r = self.run_script("unlink.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        for prof in (self.claude, os.path.join(self.home, ".claude"), home2):
            self.assertFalse(os.path.lexists(os.path.join(prof, "skills", "herdr")), prof)
            left = os.path.join(prof, "CLAUDE.md")
            if prof == self.claude:     # it has text of the person's
                self.assertNotIn("new block", read(left))
            else:                       # it only had the block
                self.assertFalse(os.path.exists(left), prof)

    def test_new_person_installs_and_removes_both_profiles(self):
        shutil.rmtree(os.path.join(self.new, ".git")); shutil.rmtree(os.path.join(self.new, "feedback"))
        write(self.preferences, "module.accounts=on\n")      # off for a new person until they choose it
        home2 = os.path.join(self.home, ".claude-home")
        os.makedirs(home2)
        self.second_profile("~/.claude-home\n")
        self.link()
        self.assertEqual(self.menu(), {"programs": {"claude-second": {**ENTRY, "name": "Claude Code (second)",
                                                                      "run": ["my-claude", "second"]}}})
        self.assertIn("new block", read(os.path.join(home2, "CLAUDE.md")))
        self.old_guards(self.claude, home2)
        r = self.run_script("unlink.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(home2, "skills", "herdr")))
        self.assertFalse(os.path.exists(os.path.join(home2, "CLAUDE.md")))
        self.assertFalse(os.path.exists(self.programs))

    def test_missing_second_profile_folder_is_explained(self):
        self.second_profile("~/.claude-home\n")
        r = self.link()
        self.assertIn("the second Claude profile " + os.path.join(self.home, ".claude-home") + " does not exist", r.stderr)
        self.assertIn("then my-claude personal and /login", r.stderr)
        self.assertNotIn("CLAUDE_CONFIG_DIR=", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude-home")))

    def test_menu_entry_merged_field_by_field_and_removed_alone(self):
        os.makedirs(os.path.join(self.home, ".claude-home"))
        self.second_profile("~/.claude-home\n")
        mine = {"programs": {"lazygit": {"name": "Git", "tile": "#f05032"},
                             "claude-personal": {"name": "old name", "tile": "#123456"}},
                "shells": ["xonsh"]}
        write(self.programs, json.dumps(mine))
        r = self.link()
        self.assertIn(f"{self.programs}: the + menu entry claude-personal", r.stdout)
        d = self.menu()
        self.assertEqual(d["programs"]["lazygit"], mine["programs"]["lazygit"])
        self.assertEqual(d["shells"], ["xonsh"])
        # Only run is ours: the user's name (and extra fields) stay.
        self.assertEqual(d["programs"]["claude-personal"], dict(ENTRY, name="old name", tile="#123456"))
        self.old_guards(self.claude, os.path.join(self.home, ".claude-home"))
        r = self.run_script("unlink.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.menu(), {"programs": {"lazygit": mine["programs"]["lazygit"]}, "shells": ["xonsh"]})
        # An entry of the user's with that key that does not run my-claude stays, on link and unlink.
        theirs = {"programs": {"claude-personal": {"name": "mine", "run": ["claude"]}}}
        write(self.programs, json.dumps(theirs))
        r = self.link()
        self.assertIn("does not run my-claude personal; leaving it alone", r.stderr)
        self.assertEqual(self.menu(), theirs)
        r = self.run_script("unlink.sh")
        self.assertIn("does not run my-claude personal; leaving it alone", r.stderr)
        self.assertEqual(self.menu(), theirs)

    def test_menu_file_created_and_broken_one_left_alone(self):
        os.makedirs(os.path.join(self.home, ".claude-home"))
        self.second_profile("~/.claude-home\n")
        self.link()
        self.assertEqual(self.menu(), {"programs": {"claude-personal": ENTRY}})
        write(self.programs, "{ not json")
        r = self.link()
        self.assertIn("could not be read as JSON", r.stderr)
        self.assertEqual(read(self.programs), "{ not json")


class TestLinkGitConfig(LinkBase):
    """link.sh sets pull.rebase / rebase.autoStash in the repo unless the repo's own config has them: a
    system or global value (Git for Windows: pull.rebase=false system-wide) does not count."""

    def git(self, *args, **env):
        return subprocess.run(["git", "-C", self.new, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                              env={**home_env(self.home), **env})

    def test_only_the_repos_own_value_counts(self):
        self.git("init", "-q")
        system = os.path.join(self.tmp, "gitconfig-system")
        write(system, "[pull]\n\trebase = false\n[rebase]\n\tautoStash = false\n")
        self.git("config", "--local", "rebase.autoStash", "false")   # the user's own repo value
        env = {"GIT_CONFIG_SYSTEM": system, "GIT_CONFIG_GLOBAL": system}
        r = subprocess.run([*SH, os.path.join(self.new, "scripts", "link.sh"), "--add"], cwd=self.tmp,
                           env=self.env(HERDR_APP_HOME=self.app, CLAUDE_CONFIG_DIR=self.claude,
                                        MY_HERDR_PYTHON=sys.executable, **env),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("config", "--local", "--get", "pull.rebase").stdout.strip(), "true")
        self.assertEqual(self.git("config", "--local", "--get", "rebase.autoStash").stdout.strip(), "false")


@unittest.skipUnless(IS_WSL, "the script only runs inside WSL")
class TestWindowsAppMenu(LinkBase):
    """link-windows-from-wsl.sh and the Windows app folder's programs.json. powershell.exe and wslpath are
    fakes; C:\\Users\\x is a temporary folder."""

    def setUp(self):
        super().setUp()
        self.from_before(self.new)
        self.installed()
        self.winhome = os.path.join(self.tmp, "winhome")
        self.programs = os.path.join(self.winhome, ".config", "herdr-app", "programs.json")
        wtmp = os.path.join(self.tmp, "wtmp"); os.makedirs(wtmp)
        executable(os.path.join(self.bin, "powershell.exe"), f"""#!/bin/sh
case "$*" in
  *USERPROFILE*) echo 'C:\\Users\\x' ;;
  *GetTempPath*) echo '{wtmp}/' ;;
esac
""")
        executable(os.path.join(self.bin, "wslpath"), f"""#!/bin/sh
if [ "$1" = -w ]; then printf '\\\\\\\\wsl.localhost\\\\U%s\\n' "$(printf '%s' "$2" | tr / '\\\\')"; exit 0; fi
case "$1" in
  'C:\\Users\\x'*) printf '%s%s\\n' '{self.winhome}' "$(printf '%s' "${{1#'C:\\Users\\x'}}" | tr '\\\\' /)" ;;
  *) printf '%s\\n' "$1" ;;
esac
""")

    def run_win(self, *args):
        r = self.run_script("link-windows-from-wsl.sh", *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def menu(self):
        with open(self.programs, encoding="utf-8") as f:
            return json.load(f)

    def test_what_powershell_copies_is_written_down_and_goes(self):
        self.assertEqual(self.run_script("link.sh").returncode, 0)
        fake, seed = os.path.join(self.bin, "powershell.exe"), os.path.join(os.path.dirname(self.programs), "settings.json")
        os.makedirs(os.path.dirname(seed), exist_ok=True)
        executable(fake, read(fake).replace("esac", f"  *-File*) echo '{{}}' > '{seed}' ;;\nesac"))

        def written():
            units = json.loads(read(os.path.join(self.home, ".config", "my-herdr", "installed.json")))["units"]
            return [u["file"] for u in units if "window" in u]
        self.run_win("--prune")
        self.assertEqual(written(), [])
        os.remove(seed)
        self.run_win("--add")
        self.assertEqual(written(), [os.path.realpath(seed)])
        self.run_win("--unlink")
        self.assertEqual((written(), os.path.exists(seed)), ([], False))

    def test_single_account_writes_nothing(self):
        self.run_win("--add")
        self.assertFalse(os.path.exists(self.programs))

    def test_entry_added_kept_with_others_and_removed_alone(self):
        os.makedirs(os.path.join(self.home, ".claude-home"))
        self.second_profile("~/.claude-home\n")
        theirs = {"programs": {"lazygit": {"name": "Git"}}, "shells": ["xonsh"]}
        write(self.programs, json.dumps(theirs))
        r = self.run_win()
        self.assertIn(f"updated: {self.programs}", r.stdout)
        self.assertEqual(self.menu(), {"programs": {"lazygit": {"name": "Git"}, "claude-personal": ENTRY}, "shells": ["xonsh"]})
        self.assertNotIn("updated:", self.run_win("--add").stdout)   # idempotent
        self.run_win("--prune")                                       # --prune alone does not touch it
        self.assertIn("claude-personal", self.menu()["programs"])
        self.run_win("--unlink")
        self.assertEqual(self.menu(), theirs)

    def test_no_entry_with_that_module_off(self):
        self.second_profile("~/.claude-home\n")
        self.run_win("--add")
        self.assertIn("claude-personal", self.menu()["programs"])
        write(self.preferences, "module.accounts=off\n")
        self.installed("accounts")
        self.run_win("--add")
        self.assertEqual(self.menu(), {"programs": {}})

    def test_no_second_profile_removes_it_and_broken_json_is_left_alone(self):
        write(self.programs, json.dumps({"programs": {"claude-personal": ENTRY}}))
        self.run_win("--add")
        self.assertEqual(self.menu(), {"programs": {}})
        self.second_profile("~/.claude-home\n")
        write(self.programs, "{ broken")
        r = self.run_win("--add")
        self.assertIn("could not be read as JSON", r.stderr)
        self.assertEqual(read(self.programs), "{ broken")

class TestLinkSettingsCopy(LinkBase):
    """settings.json is the machine's (zoom, sounds, WSL distro): link.sh copies it, never links it."""

    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.new, "herdr", "config", "settings.json")
        with open(self.src, "w", encoding="utf-8") as f:
            f.write('{"zoom": 1}\n')
        self.dest = os.path.join(self.app, "settings.json")

    def link(self):
        r = self.run_script("link.sh", "--add")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_missing_is_seeded_as_a_copy(self):
        self.link()
        self.assertFalse(os.path.islink(self.dest))
        with open(self.dest, encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"zoom": 1}\n')
        self.assertTrue(os.path.islink(os.path.join(self.app, "keys.json")))   # keys.json stays linked

    def test_old_link_to_the_repo_becomes_a_copy(self):
        os.symlink(self.src, self.dest)
        out = self.link()
        self.assertIn(f"- {self.dest} (a link to {self.src})", out)
        self.assertIn(f"+ {self.dest}\n", out)
        self.assertFalse(os.path.islink(self.dest))
        self.assertTrue(os.path.exists(self.src))   # the repo file is untouched

    def test_own_file_is_left_alone(self):
        with open(self.dest, "w", encoding="utf-8") as f:
            f.write('{"zoom": 1.5}\n')
        self.link()
        with open(self.dest, encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"zoom": 1.5}\n')


if __name__ == "__main__":
    unittest.main()


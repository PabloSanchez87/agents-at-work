"""my-try (scripts/try.sh): test windows for a worktree's mods; how herdr-window, reload.sh and selftest.sh
pick that window inside a worktree; and tryName of herdr/mods/my-tabs/try-window.js. hc and herdr-app are
stubs on a minimal PATH (no real window is opened or asked)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from _home import home_env
from _marks import slow
from _platform import posix_only, SH, executable, rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(REPO, "scripts")

# herdr-app stub: logs "<HERDR_APP_HOME> <args>"; `status` answers only if <home>/up exists.
HERDR_APP = """#!/bin/sh
echo "${HERDR_APP_HOME:-default} $*" >> "$STUB_LOG"
case "$1" in
  status) [ -f "${HERDR_APP_HOME:-/nonexistent}/up" ] && { echo '{"space": "sp1", "layout": "my", "errors": []}'; exit 0; }; exit 1 ;;
esac

exit 0
"""
# hc stub: logs its arguments; `run` "opens" the window by creating <home>/up, or starts the fake agent (t42): its
# real program (AGENT_LOOP) in the background, output to $STUB_LOG.osc, pid in $STUB_LOG.pids, its herdr.tab label in
# $STUB_LOG.tab (`get` returns it, or another one when $STUB_LOG.stale exists: the address names another terminal),
# and status app my-try-fake while live, unless $STUB_LOG.restored exists (herdr restored it as a shell).
# `kill` stops every program it started.
HC = """#!/bin/sh
echo "hc $*" >> "$STUB_LOG"
if [ "$1" = run ]; then
  for a in "$@"; do case "$a" in HERDR_APP_HOME=*) touch "${a#HERDR_APP_HOME=}/up" ;; esac; done
  case "$*" in
    *herdr.space=*)
      for a in "$@"; do case "$a" in herdr.tab=*) echo "${a#herdr.tab=}" > "$STUB_LOG.tab" ;; esac; done
      while [ "$1" != -- ]; do shift; done; shift
      "$@" </dev/null >>"$STUB_LOG.osc" 2>&1 &
      echo "$!" >> "$STUB_LOG.pids"
      echo '{"address": "t42", "parent": "t1"}' ;;
    *) echo '{"address": "t9", "name": "x"}' ;;
  esac
fi
if [ "$1" = get ]; then
  st=live; [ -f "$STUB_LOG.dead" ] && st=exited
  tab=$(cat "$STUB_LOG.tab" 2>/dev/null); [ -f "$STUB_LOG.stale" ] && tab=tbother
  app='"status": {"app": "my-try-fake", "state": "working"}'; [ -f "$STUB_LOG.restored" ] && app='"status": null'
  [ "$st" = live ] || app='"status": null'
  printf '{"state": "%s", %s, "labels": {"herdr.tab": "%s"}}\n' "$st" "$app" "$tab"
fi
if [ "$1" = kill ] && [ -f "$STUB_LOG.pids" ]; then while read -r p; do kill "$p" 2>/dev/null; done < "$STUB_LOG.pids"; fi
if [ "$1" = server ]; then echo "server-session=${HC_SESSION:-}" >> "$STUB_LOG"; fi
# server status: core id "c-<session>" ("c-user" for the default), "c-new" for the session when $STUB_LOG.newcore
# exists (the name now answers with another core); $STUB_LOG.nosession: HC_SESSION ignored (the user's core answers).
if [ "$1 $2" = "server status" ]; then
  s=${HC_SESSION:-user}; [ -f "$STUB_LOG.nosession" ] && s=user
  [ "$s" != user ] && [ -f "$STUB_LOG.newcore" ] && s=new
  printf '{\n  "core": {\n    "id": "c-%s",\n    "name": "x"\n  },\n  "live": 1\n}\n' "$s"
fi
exit 0
"""


def sh(cmd, cwd, env, check=False):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=check)


@posix_only("my-try opens a Linux window (Linux/WSL only)")
class TryBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        for name, body in (("herdr-app", HERDR_APP), ("hc", HC)):
            executable(os.path.join(self.bin, name), body)
        self.log = os.path.join(self.tmp, "log")
        self.root = os.path.join(self.tmp, "try")
        self.vars = home_env(self.tmp, {"PATH": f"{self.bin}:/usr/bin:/bin", "STUB_LOG": self.log, "MY_TRY_ROOT": self.root,
                                        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"})
        # A repo with our scripts and one mod, and a linked worktree of it.
        self.main = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.main, "herdr", "mods", "my-tabs"))
        os.makedirs(os.path.join(self.main, "herdr", "layouts"))
        os.makedirs(os.path.join(self.main, "herdr", "config"))
        shutil.copytree(SCRIPTS, os.path.join(self.main, "scripts"), ignore=shutil.ignore_patterns("__pycache__"))
        for rel, body in (("herdr/mods/my-tabs/main.js", "//"), ("herdr/layouts/my.json", "{}"),
                          ("herdr/config/settings.json", "{}")):
            with open(os.path.join(self.main, rel), "w") as f:
                f.write(body)
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", self.main]
        sh(["git", "init", "-q", "-b", "main", self.main], self.tmp, self.vars, check=True)
        sh(g + ["add", "-A"], self.tmp, self.vars, check=True)
        sh(g + ["commit", "-qm", "x"], self.tmp, self.vars, check=True)
        self.wt = os.path.join(self.tmp, "wt-feature")
        sh(g + ["worktree", "add", "-q", "-b", "feature", self.wt], self.tmp, self.vars, check=True)

    def name(self, path):
        """The test window's name for a worktree path: folder name + "-" + cksum of the (physical) path."""
        path = os.path.realpath(path)
        ck = subprocess.run(["cksum"], input=path, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=60).stdout.split()[0]
        base = re.sub(r"[^a-z0-9_.-]", "-", os.path.basename(path).lower())[:17].rstrip("-_.") or "w"
        return f"{base}-{ck}"

    def home(self, path=None):
        return os.path.join(self.root, self.name(path or self.wt))

    def run_try(self, *args, cwd=None):
        return sh([*SH, os.path.join(self.main, "scripts", "try.sh"), *args], cwd or self.wt, self.vars)

    def stub_log(self):
        if not os.path.exists(self.log):
            return ""
        with open(self.log) as f:
            return f.read()


class TryScript(TryBase):
    def test_open_builds_the_app_folder_from_the_worktree(self):
        r = self.run_try("open")
        self.assertEqual(r.returncode, 0, r.stderr)
        home = self.home()
        self.assertEqual(os.readlink(os.path.join(home, "mods", "my-tabs")),
                         os.path.join(self.wt, "herdr", "mods", "my-tabs"))
        self.assertTrue(os.path.islink(os.path.join(home, "layouts", "my.json")))
        settings = os.path.join(home, "settings.json")
        self.assertTrue(os.path.isfile(settings) and not os.path.islink(settings))   # a copy: herdr writes to it
        log = self.stub_log()
        self.assertIn(f"hc run --bg --no-notify --name try-{self.name(self.wt)}", log)
        with open(os.path.join(home, "worktree")) as f:
            self.assertEqual(f.read().strip(), os.path.realpath(self.wt))
        self.assertIn(f"{home} do layout.switch --name my", log)
        self.assertNotIn("default ", log)                                            # the user's window: never asked

    def test_long_folder_name_gives_a_valid_hc_name(self):
        """my-issue worktrees have long names (issue-111-my-status-more-compact-…): hc allows 1-32 of a-z 0-9 - _ ."""
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", self.main]
        wt = os.path.join(self.tmp, "Issue-111-My-Status-more-compact-bottom-bar-no-bar")
        sh(g + ["worktree", "add", "-q", "-b", "long", wt], self.tmp, self.vars, check=True)
        r = self.run_try("open", cwd=wt)
        self.assertEqual(r.returncode, 0, r.stderr)
        m = re.search(r"--name (try-\S+)", self.stub_log())
        self.assertIsNotNone(m)
        self.assertRegex(m.group(1), r"^[a-z0-9][a-z0-9_.-]{0,31}$")
        self.assertTrue(m.group(1).startswith("try-issue-111-my-stat-"), m.group(1))
        self.assertTrue(os.path.isdir(self.home(wt)))

    def test_open_refuses_the_main_checkout(self):
        r = self.run_try("open", cwd=self.main)
        self.assertEqual(r.returncode, 2)
        self.assertIn("main checkout", r.stderr)
        self.assertFalse(os.path.exists(self.root))

    def test_close_kills_and_removes(self):
        self.run_try("open")
        r = self.run_try("close")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"hc kill try-{self.name(self.wt)}", self.stub_log())
        self.assertFalse(os.path.exists(self.home()))

    def test_close_of_a_removed_worktree_by_path(self):
        self.run_try("open")
        gone = os.path.join(os.path.realpath(self.tmp), "wt-feature-gone")
        os.makedirs(self.home(gone))
        r = self.run_try("close", gone, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.home(gone)))
        self.assertTrue(os.path.exists(self.home()))                                 # the other one stays

    def test_same_folder_name_in_another_repo_gets_its_own_window(self):
        self.run_try("open")
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", self.main]
        sh(g + ["worktree", "add", "-q", "-b", "feature2", os.path.join(other, "wt-feature")], self.tmp, self.vars, check=True)
        r = self.run_try("open", cwd=os.path.join(other, "wt-feature"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("already open", r.stdout)
        self.assertNotEqual(self.home(), self.home(os.path.join(other, "wt-feature")))
        self.assertEqual(len(os.listdir(self.root)), 2)

    def test_open_again_relinks_new_mods(self):
        self.run_try("open")
        os.makedirs(os.path.join(self.wt, "herdr", "mods", "my-new"))
        r = self.run_try("open")
        self.assertIn("already open", r.stdout)
        self.assertTrue(os.path.islink(os.path.join(self.home(), "mods", "my-new")))

    def test_close_without_window(self):
        r = self.run_try("close")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no test window", r.stdout)
        self.assertNotIn("hc kill", self.stub_log())

    def test_status(self):
        self.assertIn("no test windows", self.run_try("status").stdout)
        self.run_try("open")
        out = self.run_try("status").stdout
        self.assertIn(f"try-{self.name(self.wt)}\topen\t{os.path.realpath(self.wt)}", out)


class InsideAWorktree(TryBase):
    def run_script(self, name, cwd):
        return sh([*SH, os.path.join(cwd, "scripts", name)], cwd, self.vars)

    def test_reload_and_selftest_refuse_without_a_test_window(self):
        for name in ("reload.sh", "selftest.sh"):
            r = self.run_script(name, self.wt)
            self.assertEqual(r.returncode, 1, name)
            self.assertIn("my-try open", r.stderr, name)
        self.assertNotIn("default ", self.stub_log())                              # the user's window: never asked

    def test_reload_refuses_when_the_test_window_is_not_running(self):
        os.makedirs(self.home())                    # folder left behind, window gone
        r = self.run_script("reload.sh", self.wt)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not running", r.stderr)
        self.assertNotIn("default ", self.stub_log())

    def test_reload_uses_the_test_window(self):
        home = self.home()
        os.makedirs(os.path.join(home, "layouts"))
        open(os.path.join(home, "up"), "w").close()
        r = sh([*SH, os.path.join(self.wt, "scripts", "reload.sh"), "0"], self.wt, self.vars)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"{home} do layout.switch", self.stub_log())
        self.assertNotIn("default ", self.stub_log())

    def test_main_checkout_is_unchanged(self):
        r = self.run_script("reload.sh", self.main)
        self.assertNotIn("my-try", r.stderr)
        self.assertIn("default status", self.stub_log())

    def test_herdr_window_redirects_only_shot_and_check(self):
        home = self.home()
        os.makedirs(home)
        open(os.path.join(home, "up"), "w").close()
        hv = os.path.join(self.main, "scripts", "herdr-window")
        sub = os.path.join(self.wt, "herdr")                                    # from a subfolder too
        sh([*SH, hv, "shot", os.path.join(self.tmp, "x.png")], sub, self.vars)
        self.assertIn(f"{home} shot", self.stub_log())
        sh([*SH, hv, "do", "pane.split"], sub, self.vars)                      # user-facing: not redirected
        self.assertNotIn(f"{home} do", self.stub_log())
        # check: the given folder's worktree, from anywhere (here the temp folder, not a worktree).
        sh([*SH, hv, "check", os.path.join(self.wt, "herdr", "mods", "my-tabs")], self.tmp, self.vars)
        self.assertIn(f"{home} check {os.path.join(self.wt, 'herdr', 'mods', 'my-tabs')}", self.stub_log())
        # HERDR_APP_HOME set by hand wins.
        sh([*SH, hv, "shot", "y.png"], self.wt, {**self.vars, "HERDR_APP_HOME": "/x"})
        self.assertIn("/x status", self.stub_log())


class DriveTheTestWindow(TryBase):
    """my-try do, show and agent: they talk to the test window only, never to the user's."""
    def open_window(self):
        home = self.home()
        os.makedirs(home)
        open(os.path.join(home, "up"), "w").close()
        return home

    def setUp(self):
        super().setUp()
        self.addCleanup(self.kill_programs)

    def kill_programs(self):
        if os.path.exists(self.log + ".pids"):
            for p in open(self.log + ".pids").read().split():
                try:
                    os.kill(int(p), 9)
                except OSError:
                    pass

    def reports(self, n):
        """The OSC 7501 reports the real fake agent printed, once there are n (up to 10 s)."""
        p, deadline = self.log + ".osc", time.monotonic() + 10
        while True:
            data = open(p, "rb").read() if os.path.exists(p) else b""
            found = re.findall(rb"\x1b\]7501;([^\x1b]*)\x1b\\", data)
            if len(found) >= n or time.monotonic() > deadline:
                return data, [f.decode() for f in found]
            time.sleep(0.05)

    def test_do_and_show_go_to_the_test_window(self):
        home = self.open_window()
        r = self.run_try("do", "pane.split", "--direction", "right")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"{home} do pane.split --direction right", self.stub_log())
        r = self.run_try("show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('"layout": "my"', r.stdout)
        self.assertNotIn("default ", self.stub_log())

    def test_without_the_window_or_outside_a_worktree(self):
        r = self.run_try("do", "pane.split")
        self.assertEqual(r.returncode, 1)
        self.assertIn("my-try open", r.stderr)
        r = self.run_try("agent", "working", cwd=self.main)
        self.assertEqual(r.returncode, 3)
        self.assertIn("linked worktree", r.stderr)
        self.assertNotIn(" do ", self.stub_log())

    def test_bad_arguments(self):
        self.open_window()
        for args in (["do"], ["agent"], ["agent", "sleeping"], ["agent", "blocked", "--kind", "x"],
                     ["agent", "idle", "--x"], ["agent", "blocked", "--kind"], ["agent", "idle", "--msg"]):
            r = self.run_try(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn("my-try: ", r.stderr, args)                              # die's message, not the shell's
        self.assertNotIn("herdr.space=", self.stub_log())

    def test_fake_agent_reports_states_through_osc_7501_and_ends(self):
        home = self.open_window()
        r = self.run_try("agent", "working")
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.stub_log()
        self.assertRegex(log, r"hc run --bg --no-notify --label herdr.space=sp1 --label herdr.tab=tb[0-9a-f]{32} -- sh -c ")
        self.assertRegex(log, f"{re.escape(home)} do tab.rename --id tb[0-9a-f]{{32}} --name my-try agent")
        r = self.run_try("agent", "blocked", "--kind", "question", "--msg", "Allow?")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.stub_log().count("herdr.space="), 1)                # the same tab
        data, found = self.reports(2)
        self.assertEqual(found, ["state=working:app=my-try-fake",
                                 "state=blocked:app=my-try-fake:kind=question:msg=QWxsb3c/"])
        self.assertIn(b"\x1b]7501;state=working:app=my-try-fake\x1b\\reported: state=working", data)
        r = self.run_try("agent", "clear")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hc kill t42", self.stub_log())
        self.assertFalse(os.path.exists(os.path.join(home, "agent.fifo")))

    def test_a_stale_address_is_never_killed(self):
        home = self.open_window()
        self.run_try("agent", "working")
        open(self.log + ".stale", "w").close()                                    # t42 is another terminal now
        r = self.run_try("agent", "clear")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("hc kill t42", self.stub_log())
        self.assertFalse(os.path.exists(os.path.join(home, "agent")))

    def test_a_restored_shell_with_the_same_address_and_label_is_never_killed(self):
        home = self.open_window()
        self.run_try("agent", "working")
        open(self.log + ".restored", "w").close()
        for args in (["agent", "clear"], ["close"]):
            if args == ["close"]:
                self.run_try("agent", "working")                                  # a new fake, then restored too
                os.remove(os.path.join(home, "up"))
            r = self.run_try(*args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("hc kill t42", self.stub_log(), args)

    def test_never_writes_into_a_plain_file(self):
        home = self.open_window()
        self.run_try("agent", "working")
        self.reports(1)
        fifo = os.path.join(home, "agent.fifo")
        os.remove(fifo)
        open(fifo, "w").close()
        r = self.run_try("agent", "idle")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not the fake agent's FIFO", r.stderr)
        self.assertEqual(open(fifo).read(), "")

    def test_never_writes_through_a_symlink(self):
        home = self.open_window()
        self.run_try("agent", "working")
        self.reports(1)
        fifo, other = os.path.join(home, "agent.fifo"), os.path.join(self.tmp, "other.fifo")
        os.mkfifo(other)
        os.remove(fifo)
        os.symlink(other, fifo)
        r = self.run_try("agent", "idle")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not the fake agent's FIFO", r.stderr)

    def test_a_dead_fake_agent_gets_a_new_tab_and_close_ends_it(self):
        self.open_window()
        self.run_try("agent", "done")
        open(self.log + ".dead", "w").close()                                     # its tab was closed by hand
        r = self.run_try("agent", "idle")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.stub_log().count("herdr.space="), 2)
        os.remove(self.log + ".dead")
        os.remove(os.path.join(self.home(), "up"))                                # the window quits at once
        r = self.run_try("close")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hc kill t42", self.stub_log())


class IsolatedWindow(TryBase):
    """my-try open --isolated: its own core and X11; plain windows behave as before."""
    @slow   # close waits for the stub window (~5 s)
    def test_isolated_window_gets_its_own_core_and_close_stops_only_it(self):
        r = self.run_try("open", "--isolated")
        self.assertEqual(r.returncode, 0, r.stderr)
        home, name = self.home(), self.name(self.wt)
        self.assertTrue(os.path.isfile(os.path.join(home, "isolated")))
        self.assertTrue(os.path.isdir(os.path.join(home, "state")))
        self.assertRegex(self.stub_log(), rf"-- env -u WAYLAND_DISPLAY DISPLAY=\S+ HC_SESSION=my-try-{re.escape(name)} "
                                          rf"XDG_STATE_HOME={re.escape(home)}/state HERDR_APP_NO_SOUND=1 HERDR_APP_HOME={re.escape(home)} sh -c")
        self.assertIn("isolated", r.stdout)
        with open(os.path.join(home, "core")) as f:
            self.assertEqual(f.read().strip(), f"c-my-try-{name}")   # the id close compares
        r = self.run_try("close")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"hc server stop\nserver-session=my-try-{name}\n", self.stub_log())
        self.assertFalse(os.path.exists(home))

    @slow   # close waits for the stub window (~5 s)
    def test_close_never_stops_a_core_other_than_the_one_it_opened(self):
        """The session name now answers with another core, or HC_SESSION is ignored (the user's core)."""
        for marker in ("newcore", "nosession"):
            with self.subTest(marker):
                if marker == "nosession":
                    open(self.log + ".nosession", "w").close()
                self.assertEqual(self.run_try("open", "--isolated").returncode, 0)
                if marker == "newcore":
                    open(self.log + ".newcore", "w").close()
                r = self.run_try("close")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("not stopped", r.stderr)
                self.assertNotIn("hc server stop", self.stub_log())
                self.assertFalse(os.path.exists(self.home()))
                for f in (self.log, self.log + "." + marker):
                    os.remove(f)

    def test_first_use_pins_python_xlib_by_hash(self):
        """The venv's pip gets --require-hashes and every package with its sha256."""
        executable(os.path.join(self.bin, "python3"), """#!/bin/sh
[ "$1 $2" = "-m venv" ] || exit 1
mkdir -p "$3/bin"
printf '#!/bin/sh\necho "venv $*" >> "$STUB_LOG"\ncase "$*" in *pip*) cat >> "$STUB_LOG" ;; esac\n' > "$3/bin/python"
chmod +x "$3/bin/python"
""")
        self.assertEqual(self.run_try("open", "--isolated").returncode, 0)
        self.run_try("hover", "1", "2")
        log = self.stub_log()
        cache = os.path.join(self.tmp, ".cache", "my-herdr")
        self.assertEqual(sorted(os.listdir(cache)), ["try-input-venv"])   # built beside it, renamed into place
        self.assertIn("venv -m pip install -q --require-hashes -r /dev/stdin", log)
        self.assertRegex(log, r"python-xlib==0\.33 --hash=sha256:[0-9a-f]{64}")
        self.assertRegex(log, r"six==[0-9.]+ --hash=sha256:[0-9a-f]{64}")
        self.assertIn(f"venv -I {os.path.join(self.main, 'scripts', 'try_input.py')} {self.home()} hover 1 2", log)

    def test_a_failed_first_use_leaves_no_venv(self):
        executable(os.path.join(self.bin, "python3"), '#!/bin/sh\nmkdir -p "$3/bin"\nexit 1\n')
        self.assertEqual(self.run_try("open", "--isolated").returncode, 0)
        r = self.run_try("hover", "1", "2")
        self.assertEqual(r.returncode, 2)
        self.assertIn("could not install", r.stderr)
        self.assertEqual(os.listdir(os.path.join(self.tmp, ".cache", "my-herdr")), [])

    @slow   # close waits for the stub window (~5 s)
    def test_plain_window_is_unchanged(self):
        self.assertEqual(self.run_try("open").returncode, 0)
        home = self.home()
        self.assertFalse(os.path.exists(os.path.join(home, "isolated")))
        log = self.stub_log()
        self.assertIn(f"-- env HERDR_APP_HOME={home} sh -c", log)
        self.assertNotIn("HC_SESSION", log)
        self.assertEqual(self.run_try("close").returncode, 0)
        self.assertNotIn("server", self.stub_log())                      # the user's core is never stopped

    def test_isolated_refused_while_a_plain_window_is_open(self):
        self.assertEqual(self.run_try("open").returncode, 0)
        r = self.run_try("open", "--isolated")
        self.assertEqual(r.returncode, 2)
        self.assertIn("my-try close", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home(), "isolated")))

    def fake_venv(self):
        """A venv python that only logs its arguments (no python-xlib, no display)."""
        b = os.path.join(self.tmp, ".cache", "my-herdr", "try-input-venv", "bin")
        os.makedirs(b)
        executable(os.path.join(b, "python"), '#!/bin/sh\necho "venv $*" >> "$STUB_LOG"\n')

    def test_pointer_commands_run_the_helper_on_the_isolated_window(self):
        self.fake_venv()
        self.assertEqual(self.run_try("open", "--isolated").returncode, 0)
        r = self.run_try("click", "10", "20", "right")
        self.assertEqual(r.returncode, 0, r.stderr)
        helper = os.path.join(os.path.realpath(self.main), "scripts", "try_input.py")
        self.assertIn(f"venv -I {helper} {self.home()} click 10 20 right", self.stub_log())
        r = self.run_try("agent", "working")
        self.assertEqual(r.returncode, 2)
        self.assertIn("isolated", r.stderr)

    def test_through_the_symlink_on_the_path_the_helper_is_found_beside_the_script(self):
        """my-try on the PATH is a symbolic link in ~/.local/bin (scripts/link.sh): the helper is beside its target."""
        self.fake_venv()
        self.assertEqual(self.run_try("open", "--isolated").returncode, 0)
        link = os.path.join(self.tmp, "local-bin", "my-try")
        os.makedirs(os.path.dirname(link))
        os.symlink(os.path.join(self.main, "scripts", "try.sh"), link)
        r = sh([*SH, link, "hover", "1", "2"], self.wt, self.vars)
        self.assertEqual(r.returncode, 0, r.stderr)
        helper = os.path.join(os.path.realpath(self.main), "scripts", "try_input.py")
        self.assertIn(f"venv -I {helper} {self.home()} hover 1 2", self.stub_log())

    @slow   # the refused close is followed by a real one (~5 s)
    def test_pointer_and_close_refuse_an_app_folder_made_for_another_worktree(self):
        self.fake_venv()
        self.assertEqual(self.run_try("open", "--isolated").returncode, 0)
        with open(os.path.join(self.home(), "worktree"), "w") as f:
            f.write("/elsewhere\n")
        r = self.run_try("click", "1", "1")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not made for this worktree", r.stderr)
        r = self.run_try("close")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not closed", r.stderr)
        log = self.stub_log()
        self.assertNotIn("venv", log)
        self.assertNotIn("hc kill", log)
        self.assertTrue(os.path.isdir(self.home()))

    def test_pointer_commands_refuse_a_plain_window_or_none(self):
        self.fake_venv()
        for cmd in ("hover", "click", "scroll"):
            r = self.run_try(cmd, "1", "1")
            self.assertEqual(r.returncode, 1, cmd)                       # no test window
        self.assertEqual(self.run_try("open").returncode, 0)
        for cmd in ("hover", "click", "scroll"):
            r = self.run_try(cmd, "1", "1")
            self.assertEqual(r.returncode, 2, cmd)
            self.assertIn("isolated", r.stderr)
        self.assertNotIn("venv", self.stub_log())


class TryInput(unittest.TestCase):
    """scripts/try_input.py in-process, with a fake Xlib and a fake /proc: which window it targets, the guard
    before every button, and that it never sends keys. Pure Python: runs on every platform."""
    def setUp(self):
        import importlib.util
        import types
        from unittest import mock
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.events, self.sleeps = [], []
        X = types.SimpleNamespace(AnyPropertyType=0, IsViewable=2, MotionNotify=6, ButtonPress=4, ButtonRelease=5)

        class Win:
            def __init__(w, wid, pid=None, size=(0, 0), pos=(0, 0), children=()):
                w.id, w.pid, w.size, w.pos, w.children, w.parent = wid, pid, size, pos, list(children), None
                for c in w.children:
                    c.parent = w
            def get_full_property(w, atom, kind):
                return types.SimpleNamespace(value=[w.pid]) if w.pid else None
            def get_attributes(w):
                return types.SimpleNamespace(map_state=2)
            def query_tree(w):
                return types.SimpleNamespace(children=w.children, parent=w.parent)
            def get_geometry(w):
                return types.SimpleNamespace(width=w.size[0], height=w.size[1])
            def translate_coords(w, src, x, y):
                return types.SimpleNamespace(x=-w.pos[0], y=-w.pos[1])
            def query_pointer(w):
                return types.SimpleNamespace(child=self.under)

        self.other = Win(9, pid=111, size=(500, 500))                    # another app's window
        self.win = Win(2, pid=4242, size=(1280, 820), pos=(100, 50))
        self.frame = Win(1, children=[self.win])
        self.root = Win(0, children=[self.other, self.frame])
        self.under = self.frame
        test = self

        class Display:
            def __init__(d, name):
                test.display_name = name
            def screen(d):
                return types.SimpleNamespace(root=test.root)
            def intern_atom(d, name):
                return 1
            def sync(d):
                pass

        def fake_input(d, kind, detail=0, x=None, y=None):
            self.events.append((kind, detail, x, y))

        xlib = types.ModuleType("Xlib")
        xlib.X, xlib.display = X, types.SimpleNamespace(Display=Display)
        ext = types.ModuleType("Xlib.ext")
        ext.xtest = types.SimpleNamespace(fake_input=fake_input)
        p = mock.patch.dict(sys.modules, {"Xlib": xlib, "Xlib.ext": ext})
        p.start()
        self.addCleanup(p.stop)
        spec = importlib.util.spec_from_file_location("try_input", os.path.join(REPO, "scripts", "try_input.py"))
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.proc = os.path.join(self.tmp, "proc")
        self.add_proc(4242, "herdr-app", ["HERDR_APP_HOME=/app/a", "HC_SESSION=my-try-a", "DISPLAY=:7"])
        self.add_proc(4243, "herdr-app", ["HERDR_APP_HOME=/app/b", "HC_SESSION=my-try-b", "DISPLAY=:0"])
        self.add_proc(4244, "sh", ["HERDR_APP_HOME=/app/a", "HC_SESSION=my-try-a", "DISPLAY=:0"])  # not herdr-app
        self.add_proc(4245, "herdr-app", ["HERDR_APP_HOME=/app/c", "DISPLAY=:0"])  # a plain (not isolated) launch
        self.add_proc(4246, "herdr-app", ["HERDR_APP_HOME=/app/d", "HC_SESSION=my-try-x", "DISPLAY=:0"])  # another session

    def add_proc(self, pid, comm, env):
        d = os.path.join(self.proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "comm"), "wb") as f:
            f.write(comm.encode() + b"\n")
        with open(os.path.join(d, "environ"), "wb") as f:
            f.write(b"\0".join(e.encode() for e in env) + b"\0")

    def run_input(self, *args, home="/app/a"):
        import io
        from unittest import mock
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            rc = self.mod.run(home, list(args), proc=self.proc, sleep=self.sleeps.append)
        return rc, err.getvalue()

    def buttons(self):
        return [(k, b) for k, b, _, _ in self.events if k in (4, 5)]

    def test_click_targets_the_window_of_that_app_folder(self):
        rc, err = self.run_input("click", "10", "20")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.display_name, ":7")                        # that process's own display
        self.assertIn((6, 0, 110, 70), self.events)                     # window px + its position on screen
        self.assertEqual(self.buttons(), [(4, 1), (5, 1)])
        self.assertTrue(all(k in (4, 5, 6) for k, _, _, _ in self.events))   # pointer only: no key events
        rc, _ = self.run_input("click", "1", "1", "right")
        self.assertEqual(self.buttons()[-2:], [(4, 3), (5, 3)])

    def test_scroll_and_hover(self):
        self.assertEqual(self.run_input("scroll", "5", "5", "-2")[0], 0)
        self.assertEqual(self.buttons(), [(4, 4), (5, 4), (4, 4), (5, 4)])
        self.events.clear()
        self.assertEqual(self.run_input("hover", "5", "5", "3")[0], 0)
        self.assertEqual(self.buttons(), [])
        self.assertIn(3.0, self.sleeps)

    def test_another_window_under_the_pointer_stops_before_any_button(self):
        self.under = self.other
        for args in (("click", "10", "20"), ("scroll", "10", "20", "3"), ("hover", "10", "20", "5")):
            rc, err = self.run_input(*args)
            self.assertEqual(rc, 3, args)
            self.assertIn("another window", err)
        self.assertEqual(self.buttons(), [])
        self.assertNotIn(5.0, self.sleeps)                               # hover stops before waiting there

    def test_outside_the_window_or_bad_arguments_send_nothing(self):
        for args in (("click", "1280", "5"), ("click", "-1", "5"), ("scroll", "5", "5", "0"), ("click", "5", "5", "middle"),
                     ("hover", "5", "5", "99"), ("type", "5", "5"), ("click", "5")):
            self.assertEqual(self.run_input(*args)[0], 2, args)
        self.assertEqual(self.events, [])

    def test_no_window_for_that_app_folder(self):
        self.assertEqual(self.run_input("click", "1", "1", home="/app/none")[0], 1)
        for home in ("/app/c", "/app/d"):                                # not the isolated launch of that folder
            self.win.pid = 4245 if home == "/app/c" else 4246
            self.assertEqual(self.run_input("click", "1", "1", home=home)[0], 1, home)
        self.win.pid = 4242
        self.win.pid = 999                                               # app b's process has no window
        self.assertEqual(self.run_input("click", "1", "1", home="/app/b")[0], 1)
        self.assertEqual(self.events, [])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TryName(unittest.TestCase):
    def test_try_name(self):
        with open(os.path.join(REPO, "herdr", "mods", "my-tabs", "try-window.js")) as f:
            src = re.sub(r"^export ", "", f.read(), flags=re.M)
        cases = ["/home/u/.cache/my-herdr/try/issue-42-x", "/home/u/.cache/my-herdr/try/issue-42-x/",
                 "/home/u/.config/herdr-app", "/home/u/.cache/my-herdr/try", None]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "m.mjs")
            with open(p, "w") as f:
                f.write(src + f"\nconsole.log(JSON.stringify({json.dumps(cases)}.map(tryName)));\n")
            out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=True)
        self.assertEqual(json.loads(out.stdout), ["issue-42-x", "issue-42-x", None, None, None])


if __name__ == "__main__":
    unittest.main()

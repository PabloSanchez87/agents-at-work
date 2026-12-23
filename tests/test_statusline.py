"""Tests of claude/statusline.py."""
import json, os, shutil, subprocess, sys, tempfile, time, unittest
from _home import home_env

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "claude", "statusline.py")


class SlBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # XDG_CONFIG_HOME: no second Claude profile (single account) unless a test writes one.
        self.env = home_env(os.path.join(self.tmp.name, "home"), {
            "XDG_CACHE_HOME": self.tmp.name, "XDG_CONFIG_HOME": os.path.join(self.tmp.name, "config"),
            "HC_TERMINAL_ID": "t9", "NO_COLOR": "1", "PATH": os.environ.get("PATH", "")})
        self.cc = os.path.join(self.tmp.name, "my-herdr", "cc")
        self.preferences("account.main=work\naccount.second=personal\n")   # whatever computer this checkout is on

    def preferences(self, text):
        path = os.path.join(self.tmp.name, "config", "my-herdr", "preferences")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def second_profile(self, text):
        conf = os.path.join(self.tmp.name, "config", "my-herdr")
        os.makedirs(conf, exist_ok=True)
        with open(os.path.join(conf, "second-profile"), "w", encoding="utf-8") as f:
            f.write(text)

    def tearDown(self):
        self.tmp.cleanup()

    def run_sl(self, data_in, *args, env=None, forced_encoding=None):
        e = dict(self.env, **(env or {}))
        cmd = [sys.executable] + ([] if forced_encoding else ["-I"]) + [SCRIPT, *args]
        if forced_encoding:
            e["PYTHONIOENCODING"] = forced_encoding   # simulates Windows (cp1252); -I would ignore it
        data = data_in if isinstance(data_in, bytes) else json.dumps(data_in).encode("utf-8")
        r = subprocess.run(cmd, input=data, capture_output=True, env=e, timeout=10)
        return r.returncode, r.stdout.decode("utf-8")

    def snapshot(self):
        with open(os.path.join(self.cc, "t9.json"), encoding="utf-8") as f:
            return json.load(f)


class TestStatusline(SlBase):
    def test_line_and_file_without_private_data(self):
        ev = {"session_id": "abc-1", "model": {"display_name": "Opus 5.5"}, "effort": {"level": "high"},
              "cwd": "/company/secret", "workspace": {"repo": {"owner": "company", "name": "secret"}},
              "session_name": "Análisis ÁREA client", "pr": {"url": "https://x/pr/1"},
              "context_window": {"used_percentage": 49, "total_input_tokens": 488000},
              "rate_limits": {"five_hour": {"used_percentage": 67, "resets_at": 4102444800},
                              "seven_day": {"used_percentage": 72}}, "cost": {"total_cost_usd": 118.9}}
        code, out = self.run_sl(ev)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Opus 5.5 high · ctx 49% (488k) · 5h 67% →"), out)   # single account: no label
        self.assertIn("7d 72%", out)
        self.assertNotIn("$", out)
        text = json.dumps(self.snapshot())
        for private in ("company", "secret", "Análisis", "pr/1", "client"):
            self.assertNotIn(private, text)

    def test_snapshot_v4_fields(self):
        ev = {"session_id": "abc-1", "model": {"display_name": "Opus 5.5"}, "effort": {"level": "high"}, "fast_mode": True,
              "context_window": {"used_percentage": 5, "total_input_tokens": 100, "context_window_size": 1000},
              "rate_limits": {"five_hour": {"used_percentage": 1, "resets_at": 10}, "seven_day": {"used_percentage": 2, "resets_at": 20}},
              "prompt_cache": {"warm": False, "expires_at": 30, "recache_tokens_if_cold": 60000}, "cost": {"total_cost_usd": 1.5}}
        code, out = self.run_sl(ev)
        s = self.snapshot()
        self.assertEqual(s["v"], 4)
        self.assertEqual(set(s), {"v", "t", "terminal", "account", "account_label", "session_id", "model", "effort", "fast", "ctx_pct", "ctx_tokens",
                                  "ctx_window", "lim_5h_pct", "lim_5h_reset", "lim_7d_pct", "lim_7d_reset", "cache_warm",
                                  "cache_expires", "cache_reload_tokens", "cost_usd"})
        self.assertEqual((s["model"], s["effort"], s["fast"], s["ctx_window"], s["lim_5h_reset"], s["lim_7d_reset"]),
                         ("Opus 5.5", "high", True, 1000, 10, 20))
        self.assertEqual((s["cache_warm"], s["cache_expires"], s["cache_reload_tokens"], s["cost_usd"]), (False, 30, 60000, 1.5))
        self.assertIn("Opus 5.5 high fast", out)
        self.assertIn("cold cache 60k", out)

    def test_windows_cp1252_does_not_break_the_line(self):
        ev = {"model": {"display_name": "Opus 5.5"}, "session_name": "Análisis ÁREA 🚀", "context_window": {"used_percentage": 5}}
        code, out = self.run_sl(ev, forced_encoding="cp1252")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "Opus 5.5 · ctx 5%")

    def test_odd_types_and_broken_input_never_fail(self):
        for ev in ({"model": {"display_name": 5}}, {"model": {"display_name": ["x"]}}, {"context_window": {"used_percentage": True}},
                   {}, [], b"", b"not json", {"context_window": {"used_percentage": float("nan")}}):
            data = ev if isinstance(ev, bytes) else json.dumps(ev).encode()
            code, out = self.run_sl(data)
            self.assertEqual(code, 0, ev)
            self.assertNotIn("nan", out)

    def test_no_orphan_temp_files_and_end_deletes(self):
        self.run_sl({"context_window": {"used_percentage": 3}})
        self.assertEqual(sorted(os.listdir(self.cc)), ["t9.json"])
        self.run_sl({"session_id": "abc-1"}, "end")
        self.assertEqual(os.listdir(self.cc), [])

    def test_raw_dump_outside_cc_and_deleted(self):
        raw = os.path.join(self.tmp.name, "my-herdr", "debug", "statusline-raw.json")
        self.run_sl({"cwd": "/x"}, env={"MY_HERDR_SL_RAW": "1"})
        self.assertTrue(os.path.exists(raw))
        self.run_sl({"cwd": "/x"})
        self.assertFalse(os.path.exists(raw))

    def test_narrow_drops_pieces_and_keeps_the_context(self):
        ev = {"model": {"display_name": "Opus 5.5"}, "context_window": {"used_percentage": 93, "total_input_tokens": 488000},
              "rate_limits": {"five_hour": {"used_percentage": 92, "resets_at": 4102444800}, "seven_day": {"used_percentage": 80}}}
        code, out = self.run_sl(ev, env={"COLUMNS": "20"})
        self.assertEqual(out.strip(), "ctx 93% (488k)")

    def test_account_from_claude_config_dir(self):
        home = os.path.join(self.tmp.name, "home")
        ev = {"context_window": {"used_percentage": 5}}
        self.second_profile("~/.claude-personal\n")
        os.makedirs(os.path.join(home, ".claude"))
        os.makedirs(os.path.join(home, ".claude-personal"))
        os.symlink(os.path.join(home, ".claude"), os.path.join(home, "alias"))
        os.symlink(os.path.join(home, ".claude-personal"), os.path.join(home, "alias-p"))
        label = {"main": "work", "second": "personal"}
        for config, expected in ((None, "main"), ("~/.claude", "main"), (home + "/.claude/", "main"),
                                 ("~/.claude-personal", "second"), ("/opt/profiles/client-x", "client-x"),
                                 ("/opt/odd:name", "other"), ("/opt/x/work", "other"), ("/opt/x/personal", "other"),
                                 ("/opt/x/main", "other"), ("/opt/x/second", "other"),
                                 (home + "/alias", "main"), (home + "/alias-p/", "second")):
            env = home_env(home, {"CLAUDE_CONFIG_DIR": config} if config else {})
            code, out = self.run_sl(ev, env=env)
            s, shown = self.snapshot(), label.get(expected, expected)
            self.assertEqual((s["account"], s["account_label"]), (expected, shown), config)
            self.assertEqual(out.strip(), f"{shown} · ctx 5%", config)

    def test_seven_day_always_shown(self):
        ev = {"rate_limits": {"five_hour": {"used_percentage": 3}, "seven_day": {"used_percentage": 12}}}
        code, out = self.run_sl(ev, env={"CLAUDE_CONFIG_DIR": ""})
        self.assertEqual(out.strip(), "5h 3% · 7d 12%")

    def test_single_account_has_no_label_but_the_file_keeps_it(self):
        home = os.path.join(self.tmp.name, "home")
        os.makedirs(os.path.join(home, ".claude-personal"))
        ev = {"context_window": {"used_percentage": 5}}
        for config, expected in ((None, "main"), ("~/.claude-personal", ".claude-personal")):
            env = home_env(home, {"CLAUDE_CONFIG_DIR": config} if config else {})
            code, out = self.run_sl(ev, env=env)
            self.assertEqual(out.strip(), "ctx 5%", config)
            self.assertEqual(self.snapshot()["account"], expected, config)
        # An empty file, or one naming ~/.claude itself, is a single account too.
        for text in ("", "  \n", "~/.claude\n"):
            self.second_profile(text)
            self.assertEqual(self.run_sl(ev, env=home_env(home, {}))[1].strip(), "ctx 5%", text)

    def test_second_profile_with_another_name(self):
        home = os.path.join(self.tmp.name, "home")
        os.makedirs(os.path.join(home, ".claude-home"))
        self.second_profile('\ufeff"~/.claude-home"  \r\n')   # BOM, quotes, CRLF (a Windows editor)
        ev = {"context_window": {"used_percentage": 5}}
        code, out = self.run_sl(ev, env=home_env(home, {"CLAUDE_CONFIG_DIR": home + "/.claude-home"}))
        self.assertEqual(out.strip(), "personal · ctx 5%")
        self.assertEqual(self.run_sl(ev, env=home_env(home, {}))[1].strip(), "work · ctx 5%")
        code, out = self.run_sl(ev, env=home_env(home, {"CLAUDE_CONFIG_DIR": "~/.claude-personal"}))
        self.assertEqual(out.strip(), ".claude-personal · ctx 5%")

    def test_account_file_keeps_the_last_known_usage(self):
        accounts = os.path.join(self.tmp.name, "my-herdr", "accounts")
        self.run_sl({"context_window": {"used_percentage": 5}})
        self.assertFalse(os.path.exists(accounts))   # no limits: nothing to keep
        ev = {"session_id": "abc-1", "rate_limits": {"five_hour": {"used_percentage": 3}, "seven_day": {"used_percentage": 12}}}
        self.run_sl(ev, env={"CLAUDE_CONFIG_DIR": os.path.join(self.tmp.name, "client-x")})
        self.run_sl(ev)
        self.run_sl({"session_id": "abc-1"}, "end")
        self.assertEqual(os.listdir(self.cc), [])
        self.assertEqual(sorted(os.listdir(accounts)), ["client-x.json", "main.json"])
        with open(os.path.join(accounts, "main.json"), encoding="utf-8") as f:
            d = json.load(f)
        self.assertEqual((d["v"], d["account"], d["account_label"], d["lim_5h_pct"], d["lim_7d_pct"]), (4, "main", "work", 3, 12))


class TestAccountLabels(SlBase):
    """The labels on each kind of computer, in a copy of the checkout and with no git to run."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp.name, "repo")
        for name in ("claude/statusline.py", "scripts/preferences.py"):
            os.makedirs(os.path.dirname(os.path.join(self.repo, name)), exist_ok=True)
            shutil.copy(os.path.join(os.path.dirname(os.path.dirname(SCRIPT)), name), os.path.join(self.repo, name))
        self.env["PATH"] = os.path.join(self.tmp.name, "nothing")
        self.preferences("")
        self.second_profile("~/.claude-two\n")

    def from_before(self):
        path = os.path.join(self.repo, "feedback", "work", "a.md")
        os.makedirs(os.path.dirname(path))
        open(path, "w").close()
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        for args in (["init", "-q"], ["add", "feedback"]):
            subprocess.run(["git", "-C", self.repo, *args], check=True, env=env, stdin=subprocess.DEVNULL, timeout=60)

    def shown(self):
        got = []
        for config in ("~/.claude", "~/.claude-two"):
            r = subprocess.run([sys.executable, "-I", os.path.join(self.repo, "claude", "statusline.py")], timeout=30,
                               input=b'{"context_window": {"used_percentage": 5}}', capture_output=True,
                               env={**self.env, "CLAUDE_CONFIG_DIR": config})
            s = self.snapshot()
            self.assertEqual(r.stdout.decode("utf-8").strip(), f"{s['account_label']} · ctx 5%")
            got.append((s["account"], s["account_label"]))
        return got

    def labels_file(self):
        with open(os.path.join(self.tmp.name, "my-herdr", "account-labels.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_new_person(self):
        self.assertEqual(self.shown(), [("main", "main"), ("second", "second")])
        self.assertEqual(self.labels_file(), {"v": 1, "main": "main", "second": "second", "codex": "main", "agy": "main"})

    def test_computer_from_before(self):
        self.from_before()
        self.assertEqual(self.shown(), [("main", "work"), ("second", "personal")])
        self.assertEqual(self.labels_file(), {"v": 1, "main": "work", "second": "personal", "codex": "work", "agy": "personal"})

    def test_chosen_labels(self):
        self.from_before()
        self.preferences("account.main=office\naccount.second=home\n")
        self.assertEqual(self.shown(), [("main", "office"), ("second", "home")])

    def test_a_bad_label_or_file_never_breaks_the_line(self):
        for text in ("account.main=A B\n", "account.main=second\n", "no value\n"):
            self.preferences(text)
            self.assertEqual(self.shown(), [("main", "main"), ("second", "second")], text)


class TestResume(unittest.TestCase):
    """OSC 7577: the logic is tested in-process, with a fake tty (a file)."""

    def setUp(self):
        import importlib.util
        self.tmp = tempfile.TemporaryDirectory()
        self.tty = os.path.join(self.tmp.name, "tty")
        self.saved = {k: os.environ.get(k) for k in ("XDG_CACHE_HOME", "HC_TERMINAL_ID", "OSC7577_TOKEN", "MY_HERDR_TTY")}
        os.environ.update(XDG_CACHE_HOME=self.tmp.name, HC_TERMINAL_ID="t9", OSC7577_TOKEN="secret", MY_HERDR_TTY=self.tty)
        spec = importlib.util.spec_from_file_location("sl", SCRIPT)
        self.sl = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.sl)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        self.tmp.cleanup()

    def output(self):
        try:
            with open(self.tty, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def test_signature_as_the_spec(self):
        import hashlib, re
        seq = self.sl.osc7577("secret", 42, "clear=1")
        m = re.fullmatch(r"\x1b\]7577;(pid=42:time=\d+:clear=1):mac=([0-9a-f]{64})\x07", seq)
        self.assertTrue(m, repr(seq))
        self.assertEqual(m.group(2), hashlib.sha256((m.group(1) + ":secret").encode()).hexdigest())

    def test_argv_from_shell_goes_back_to_the_shell(self):
        self.assertEqual(self.sl.resume_argv("abc", False), ["claude", "--resume", "abc"])
        a = self.sl.resume_argv("abc", True)
        self.assertEqual(a[0], "sh"); self.assertIn("--resume", a[2]); self.assertEqual(a[-1], "abc")

    def test_declares_once_and_exit_cancels_it(self):
        self.sl.claude_pid = lambda: (4242, True)
        r = self.sl.summary({"session_id": "abc-1"})
        ev = {"session_id": "abc-1", "workspace": {"current_dir": "/tmp/x"}}
        self.sl.declare_resume(ev, r)
        self.sl.declare_resume(ev, r)                    # same: not repeated
        self.assertEqual(self.output().count("\x1b]7577;pid=4242"), 1)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "my-herdr", "resume", "t9")))
        self.sl.declare_resume(dict(ev, session_id="abc-2"), self.sl.summary({"session_id": "abc-2"}))
        self.assertEqual(self.output().count("\x1b]7577;pid=4242"), 2)   # another session: declared
        self.sl.no_resume("t9")
        self.assertIn(":clear=1:mac=", self.output())

    def test_no_token_or_no_claude_writes_nothing(self):
        self.sl.claude_pid = lambda: (None, False)
        ev = {"session_id": "abc-1", "cwd": "/tmp"}
        self.sl.declare_resume(ev, self.sl.summary(ev))
        os.environ.pop("OSC7577_TOKEN")
        self.sl.claude_pid = lambda: (4242, False)
        self.sl.declare_resume(ev, self.sl.summary(ev))
        self.assertEqual(self.output(), "")


class TestB2(unittest.TestCase):
    """Cleaning old t*.json and resuming with the model."""

    def setUp(self):
        import importlib.util
        self.tmp = tempfile.TemporaryDirectory()
        self.tty = os.path.join(self.tmp.name, "tty")
        self.saved = {k: os.environ.get(k) for k in ("XDG_CACHE_HOME", "HC_TERMINAL_ID", "OSC7577_TOKEN", "MY_HERDR_TTY")}
        os.environ.update(XDG_CACHE_HOME=self.tmp.name, HC_TERMINAL_ID="t9", OSC7577_TOKEN="secret", MY_HERDR_TTY=self.tty)
        spec = importlib.util.spec_from_file_location("sl", SCRIPT)
        self.sl = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.sl)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        self.tmp.cleanup()

    def test_deletes_t_json_older_than_a_day(self):
        import time
        os.makedirs(self.sl.DIR)
        old, recent, session = (os.path.join(self.sl.DIR, n) for n in ("t2k.json", "t1.json", "abc.json"))
        for p in (old, recent, session):
            open(p, "w").close()
        ago = time.time() - 2 * 86400
        os.utime(old, (ago, ago)); os.utime(session, (ago, ago))
        self.sl.clean()
        self.assertEqual(sorted(os.listdir(self.sl.DIR)), ["abc.json", "t1.json"])   # the session lives 7 days

    def test_model_id_validated(self):
        self.assertEqual(self.sl.model_id({"model": {"id": "claude-opus-5-5[1m]"}}), "claude-opus-5-5[1m]")
        for bad in ("claude; rm -rf /", "a b", "x/y", "", 5, None, "é", "a" * 81):
            self.assertIsNone(self.sl.model_id({"model": {"id": bad}}), bad)

    def test_argv_with_model(self):
        self.assertEqual(self.sl.resume_argv("abc", False, "claude-opus-5-5"),
                         ["claude", "--resume", "abc", "--model", "claude-opus-5-5"])
        a = self.sl.resume_argv("abc", True, "claude-opus-5-5")
        self.assertIn('--resume "$1" --model "$2"', a[2]); self.assertEqual(a[-2:], ["abc", "claude-opus-5-5"])
        self.assertNotIn("--permission-mode", " ".join(a))   # auto mode is not kept

    def test_declares_with_model_and_redeclares_if_it_changes(self):
        import base64, re
        self.sl.claude_pid = lambda: (4242, False)
        ev = {"session_id": "abc-1", "workspace": {"current_dir": "/tmp/x"}, "model": {"id": "claude-opus-5-5"}}
        self.sl.declare_resume(ev, self.sl.summary(ev))
        with open(self.tty, encoding="utf-8") as f:
            seq = f.read()
        argv = [base64.b64decode(x).decode() for x in re.search(r"argv=([^:]*)", seq).group(1).split(",")]
        self.assertEqual(argv, ["claude", "--resume", "abc-1", "--model", "claude-opus-5-5"])
        self.sl.declare_resume(dict(ev, model={"id": "claude-sonnet-5-5"}), self.sl.summary(ev))
        with open(self.tty, encoding="utf-8") as f:
            self.assertEqual(f.read().count("\x1b]7577;"), 2)


class TestStatuslineGrant(unittest.TestCase):
    """The publish grant segment, from a fake state file under a temporary home (never the real grant)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        self.env = home_env(self.home)   # USERPROFILE too, without XDG_STATE_HOME
        self.env.update({"XDG_CACHE_HOME": self.tmp.name, "XDG_CONFIG_HOME": os.path.join(self.tmp.name, "config"),
                         "NO_COLOR": "1"})
        self.env.pop("HC_TERMINAL_ID", None)
        self.state = os.path.join(self.home, ".local", "state", "my-herdr", "publish-grant.json")

    def tearDown(self):
        self.tmp.cleanup()

    def grant(self, start, until):
        os.makedirs(os.path.dirname(self.state), exist_ok=True)
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump({"from": start, "until": until}, f)

    def run_sl(self):
        ev = {"session_id": "g1", "model": {"display_name": "Opus 5.5"}, "context_window": {"used_percentage": 5}}
        r = subprocess.run([sys.executable, "-I", SCRIPT], input=json.dumps(ev).encode(), capture_output=True,
                           env=self.env, timeout=10)
        self.assertEqual(r.returncode, 0)
        return r.stdout.decode("utf-8").strip()

    def test_no_grant_no_segment(self):
        self.assertNotIn("grant", self.run_sl())

    def test_active_grant_at_the_end(self):
        now = time.time()
        until = now + 3600
        self.grant(now - 60, until)
        out = self.run_sl()
        hhmm = time.strftime("%H:%M", time.localtime(until))
        self.assertTrue(out.endswith(" · grant →" + hhmm) or out.endswith(" · grant →" + hhmm + " tomorrow"), out)

    def test_expired_or_too_long_grant_is_ignored(self):
        now = time.time()
        for start, until in ((now - 7200, now - 60), (now - 60, now + 13 * 3600)):
            self.grant(start, until)
            self.assertNotIn("grant", self.run_sl())

    def test_tomorrow(self):
        sys.path.insert(0, os.path.dirname(SCRIPT))
        import statusline
        today = time.mktime((2026, 12, 5, 22, 0, 0, 0, 0, -1))
        self.assertEqual(statusline.grant_text(today + 3600, today), "grant →23:00")
        self.assertEqual(statusline.grant_text(today + 3 * 3600, today), "grant →01:00 tomorrow")


if __name__ == "__main__":
    unittest.main()

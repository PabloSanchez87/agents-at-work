"""The decision log of the hooks: claude/hooks/decision_log.py, the rule ids of each hook, deadline.supervise()
removing them before Claude Code reads the answer, and the PermissionDenied hook.

The hooks run as real processes (the launcher Claude Code uses: this Python, -I, the script), each with its own temp
home and MY_HERDR_DECISION_LOG_CSV in it; _home.py turns the log off for every other test."""
import csv, io, json, os, re, subprocess, sys, tempfile, time, unittest
from unittest import mock
from _platform import rmtree
from _home import home_env

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(REPO, "claude", "hooks")
sys.path.insert(0, HOOKS)
import decision_log  # noqa: E402
import deadline  # noqa: E402
import permission_denied  # noqa: E402

ROW = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d,(-|t[0-9][0-9a-z]{0,14}),[a-z_-]+,[a-z][a-z0-9-]{0,39},(deny|ask)")
G = "scripts/my_grant.py"


class Row(unittest.TestCase):
    def test_every_field_comes_from_a_closed_set_or_a_strict_pattern(self):
        env = {"HC_TERMINAL_ID": "t1g2"}
        self.assertEqual(decision_log.row("publish_gate", "grant-self", "deny", env, now=0).split(",")[1:],
                         ["t1g2", "publish_gate", "grant-self", "deny\n"])
        line = decision_log.row("some hook; rm -rf /", "Bad Rule/../x", "deny", {"HC_TERMINAL_ID": "t1 ; x"})
        self.assertEqual(line.split(",")[1:], ["-", "other", "unlabelled", "deny\n"])
        self.assertEqual(decision_log.row("zsh_words", None, "ask", {})[20:], "-,zsh_words,unlabelled,ask\n")
        for name in ("Atlas", "tX1", "t", "t1" + "a" * 20):   # only a herdr terminal id, never a name
            self.assertEqual(decision_log.row("zsh_words", "x", "ask", {"HC_TERMINAL_ID": name}).split(",")[1], "-", name)

    def test_path_is_local_and_overridable(self):
        self.assertEqual(decision_log.path({"XDG_STATE_HOME": "/s"}), os.path.join("/s", "my-herdr", "decision-log.csv"))
        self.assertEqual(decision_log.path({"XDG_STATE_HOME": "/s", "MY_HERDR_DECISION_LOG_CSV": "/x.csv"}), "/x.csv")


class Record(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.csv = os.path.join(self.tmp, "state", "decision-log.csv")
        self.env = {"MY_HERDR_DECISION_LOG_CSV": self.csv, "HC_TERMINAL_ID": "t5", "XDG_CONFIG_HOME": self.tmp}

    def rows(self):
        with open(self.csv, newline="", encoding="ascii") as f:
            return list(csv.reader(f))

    def test_one_row_per_deny_or_ask_and_no_header(self):
        # No header line: two hooks writing their first row at once could both add one.
        decision_log.record("publish_gate", "push", "ask", self.env)
        decision_log.record("secrets_guard", "secret", "deny", self.env)
        decision_log.record("publish_gate", "push", "allow", self.env)   # never logged
        rows = self.rows()
        self.assertEqual([len(r) for r in rows], [len(decision_log.COLUMNS)] * 2)
        self.assertEqual([r[1:] for r in rows], [["t5", "publish_gate", "push", "ask"],
                                                 ["t5", "secrets_guard", "secret", "deny"]])

    def test_a_stuck_write_delays_the_supervisor_at_most_log_max(self):
        # deadline.log() is what supervise() calls after the answer is out.
        with mock.patch.object(decision_log, "record", side_effect=lambda *a: time.sleep(30)):
            t = time.monotonic()
            deadline.log("publish_gate", "ask", "push", time.monotonic() + 10)
            self.assertLess(time.monotonic() - t, deadline.LOG_MAX + 2)
            t = time.monotonic()
            deadline.log("publish_gate", "ask", "push", time.monotonic() - 1)   # past the deadline: no wait at all
            self.assertLess(time.monotonic() - t, 1)

    def test_off_switch_and_failures_write_nothing_and_raise_nothing(self):
        decision_log.record("publish_gate", "push", "ask", dict(self.env, MY_HERDR_NO_DECISION_LOG="1"))
        self.assertFalse(os.path.exists(self.csv))
        os.makedirs(self.csv)   # the path is a folder: the append fails, silently
        decision_log.record("publish_gate", "push", "ask", self.env)
        blocker = os.path.join(self.tmp, "file")
        open(blocker, "w").close()   # a parent that is a file
        decision_log.record("publish_gate", "push", "ask", {"MY_HERDR_DECISION_LOG_CSV": os.path.join(blocker, "x.csv")})


class AnswerOf(unittest.TestCase):
    def test_the_rule_key_is_removed_and_the_text_is_the_one_without_it(self):
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                      "permissionDecisionReason": "caf\u00e9 \u26a0"}}
        plain = json.dumps(out)
        self.assertEqual(deadline.answer_of(json.dumps({**out, "myRule": "grant-self"})), (plain, "deny", "grant-self"))
        self.assertEqual(deadline.answer_of(plain + "\n"), (plain, "deny", None))
        self.assertEqual(deadline.answer_of(""), ("", None, None))

    def test_the_size_rule_is_the_bases_with_or_without_the_tag(self):
        # the base refuses more than MAX_ANSWER bytes read back, line ending included; the tag's own
        # bytes never change that, either way.
        def answer(size):
            o = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                        "permissionDecisionReason": ""}}
            o["hookSpecificOutput"]["permissionDecisionReason"] = "x" * (size - len(json.dumps(o)))
            return o
        M = deadline.MAX_ANSWER
        for eol in (b"\n", b"\r\n"):
            fits, over = answer(M - len(eol)), answer(M - len(eol) + 1)
            for rule in (None, "a" * 40):
                tag = {"myRule": rule} if rule else {}
                got = deadline.answer_from(json.dumps({**fits, **tag}).encode() + eol)
                self.assertEqual(got, (json.dumps(fits), "deny", rule), (eol, rule))
                self.assertIsNone(deadline.answer_from(json.dumps({**over, **tag}).encode() + eol), (eol, rule))


class ThroughTheHooks(unittest.TestCase):
    """Each hook as Claude Code runs it: one row with its fixed rule, and stdout exactly as with the log off."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        self.csv = os.path.join(self.tmp, "decision-log.csv")

    def env(self, log=True, **extra):
        e = home_env(self.tmp)
        for k in ("MY_HERDR_NO_DECISION_LOG", "CLAUDE_PID", "HC_TERMINAL_ID"):
            e.pop(k, None)
        e.update(PATH=self.tmp, MY_HERDR_DECISION_LOG_CSV=self.csv, **extra)   # no hc, no git: nothing real answers
        if not log:
            e["MY_HERDR_NO_DECISION_LOG"] = "1"
        return e

    def run_hook(self, name, event, **extra):
        outs = []
        for log in (False, True):
            r = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, name + ".py")], input=json.dumps(event),
                               capture_output=True, text=True, encoding="utf-8", env=self.env(log, **extra),
                               cwd=self.tmp, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            outs.append(r.stdout)
        self.assertEqual(outs[1], outs[0], "the log changed what Claude Code reads")
        self.assertNotIn("myRule", outs[1])
        return outs[1]

    def rows(self):
        if not os.path.exists(self.csv):
            return []
        with open(self.csv, newline="", encoding="ascii") as f:
            text = f.read()
        self.assertTrue(all(ROW.fullmatch(line) for line in text.splitlines()), text)   # every field, date included
        return list(csv.reader(io.StringIO(text)))

    def test_publish_gate(self):
        out = self.run_hook("publish_gate", {"tool_name": "Bash", "tool_input": {"command": f"python3 {G} 2h"},
                                             "cwd": REPO}, HC_TERMINAL_ID="t9")
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual([r[1:] for r in self.rows()], [["t9", "publish_gate", "grant-self", "deny"]])

    def test_feedback_off_writes_no_row_and_the_answer_is_the_same(self):
        event = {"tool_name": "Bash", "tool_input": {"command": f"python3 {G} 2h"}, "cwd": REPO}
        said, modules = self.run_hook("publish_gate", event), os.path.join(self.tmp, ".config", "my-herdr", "modules")
        self.assertEqual(json.loads(said)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(len(self.rows()), 1)
        os.makedirs(os.path.dirname(modules))
        with open(modules, "w", encoding="utf-8") as f:
            f.write("guards=on\nfeedback=off\n")
        self.assertEqual(self.run_hook("publish_gate", event), said)
        self.assertEqual(len(self.rows()), 1)
        # A file that cannot be read (a folder; not UTF-8): the same answer, and the row is written.
        os.unlink(modules)
        os.mkdir(modules)
        self.assertEqual(self.run_hook("publish_gate", event), said)
        self.assertEqual(len(self.rows()), 2)
        os.rmdir(modules)
        with open(modules, "wb") as f:
            f.write(b"feedback=off\n\xff\xfe")
        self.assertEqual(self.run_hook("publish_gate", event), said)
        self.assertEqual(len(self.rows()), 3)

    def test_remote_gate(self):
        out = self.run_hook("remote_gate", {"tool_name": "Bash", "tool_input": {"command": "hc " + "x" * 300000}})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual([r[2:] for r in self.rows()], [["remote_gate", "too-long", "deny"]])

    def test_secrets_guard_logs_no_trace_of_the_path(self):
        secret = os.path.join(self.tmp, "SECRETNAME", ".env")
        out = self.run_hook("secrets_guard", {"tool_name": "Read", "tool_input": {"file_path": secret}})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual([r[2:] for r in self.rows()], [["secrets_guard", "secret", "deny"]])
        with open(self.csv, encoding="ascii") as f:
            text = f.read()
        self.assertNotIn("SECRETNAME", text)
        self.assertNotIn(".env", text)
        self.assertTrue(all(ROW.fullmatch(line) for line in text.splitlines()), text)

    def test_zsh_words(self):
        out = self.run_hook("zsh_words", {"tool_name": "Bash", "tool_input": {"command": 'F="a b"; $F'}}, SHELL="/bin/zsh")
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual([r[2:] for r in self.rows()], [["zsh_words", "zsh-words", "deny"]])

    def test_visible_agents(self):
        out = self.run_hook("visible_agents", {"tool_name": "Agent", "tool_input": {"description": "x", "prompt": "y"}},
                            HC_TERMINAL_ID="t1")
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertEqual([r[1:] for r in self.rows()], [["t1", "visible_agents", "hidden-subagent", "ask"]])

    def test_nothing_is_logged_for_an_allowed_command(self):
        for name in ("publish_gate", "remote_gate", "secrets_guard", "zsh_words"):
            self.assertEqual(self.run_hook(name, {"tool_name": "Bash", "tool_input": {"command": "ls"}}, SHELL="/bin/zsh"),
                             "")
        self.assertEqual(self.rows(), [])

    def test_a_log_that_cannot_be_written_keeps_the_decision(self):
        os.makedirs(self.csv)
        out = self.run_hook("publish_gate", {"tool_name": "Bash", "tool_input": {"command": f"python3 {G} 2h"},
                                             "cwd": REPO})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")


class SharedCheckout(unittest.TestCase):
    def test_its_ask_is_logged_after_it_is_printed(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, tmp)
        p = os.path.join(tmp, "d.csv")
        import publish_gate, shared_checkout
        with mock.patch.object(publish_gate, "LAST", ("ask", "shared-checkout")), \
                mock.patch.dict(os.environ, {"MY_HERDR_DECISION_LOG_CSV": p, "HC_TERMINAL_ID": "t3", "XDG_CONFIG_HOME": os.path.dirname(p)}), \
                mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MY_HERDR_NO_DECISION_LOG", None)
            shared_checkout.log_last()
        with open(p, encoding="ascii") as f:
            self.assertEqual(f.read().splitlines()[0].split(",")[1:], ["t3", "shared_checkout", "shared-checkout", "ask"])


class PermissionDenied(unittest.TestCase):
    def test_only_the_category_is_kept(self):
        for reason, rule in (("[Irreversible Local Destruction] rm -rf /home/x/SECRET", "irreversible-local-destruction"),
                             ("  [Undermining Oversight]", "undermining-oversight"),
                             ("Auto mode could not evaluate this action and is blocking it for safety", "unevaluated"),
                             ("Classifier unavailable", "unavailable"),
                             ("rm -rf /home/x/SECRET [Fake]", "other"), (None, "other"), ("[" + "a" * 60 + "]", "other"),
                             ("[Project Atlas] blocked", "other-category")):   # a label is never stored as it comes
            self.assertEqual(permission_denied.rule_of(reason), rule, reason)

    def test_the_hook_writes_one_row_prints_nothing_and_exits_0(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, tmp)
        p = os.path.join(tmp, "d.csv")
        env = home_env(tmp)
        env.pop("MY_HERDR_NO_DECISION_LOG", None)
        env.update(MY_HERDR_DECISION_LOG_CSV=p, HC_TERMINAL_ID="t4")
        hook = os.path.join(HOOKS, "permission_denied.py")
        ev = {"hook_event_name": "PermissionDenied", "tool_name": "Bash", "tool_input": {"command": "rm -rf SECRETDIR"},
              "reason": "[Irreversible Local Destruction] deleting SECRETDIR"}
        for stdin in (json.dumps(ev), "not json", "[]"):
            r = subprocess.run([sys.executable, "-I", hook], input=stdin, capture_output=True, text=True,
                               encoding="utf-8", env=env, timeout=60)
            self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        with open(p, encoding="ascii") as f:
            text = f.read()
        self.assertEqual([l.split(",")[1:] for l in text.splitlines()],
                         [["t4", "auto-mode", "irreversible-local-destruction", "deny"]])
        self.assertNotIn("SECRETDIR", text)


class Reports(unittest.TestCase):
    """reports.csv: beside the decision log, fixed kinds, a herdr id as terminal, same off switch; a private
    session still writes it, the decision log not."""
    def test_rows_and_refusals(self):
        with tempfile.TemporaryDirectory() as d:
            env = {"MY_HERDR_DECISION_LOG_CSV": os.path.join(d, "s", "decision-log.csv"), "XDG_CONFIG_HOME": d}
            self.assertEqual(decision_log.reports_path(env), os.path.join(d, "s", "reports.csv"))
            decision_log.record_report("hc-send", "t12", env)
            decision_log.record_report("report-end", "t7a", env)
            for kind, t in (("other", "t12"), ("hc-send", "Atlas"), ("hc-send", "")):
                decision_log.record_report(kind, t, env)
            decision_log.record_report("hc-send", "t12", dict(env, MY_HERDR_NO_DECISION_LOG="1"))
            decision_log.record_report("hc-send", "t13", dict(env, MY_HERDR_PRIVATE="1"))   # never synced: written
            decision_log.record("zsh_words", "zsh-words", "deny", dict(env, MY_HERDR_PRIVATE="1"))
            self.assertFalse(os.path.exists(decision_log.path(env)))
            with open(decision_log.reports_path(env), encoding="ascii") as f:
                lines = f.read().splitlines()
            self.assertEqual([l[20:] for l in lines], ["t12,hc-send", "t7a,report-end", "t13,hc-send"])
            self.assertTrue(all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d,t\w+,[a-z-]+", l) for l in lines))
            os.mkdir(os.path.join(d, "my-herdr"))       # the feedback module off
            with open(os.path.join(d, "my-herdr", "modules"), "w", encoding="utf-8") as f:
                f.write("feedback=off\n")
            decision_log.record_report("hc-send", "t14", env)
            with open(decision_log.reports_path(env), encoding="ascii") as f:
                self.assertEqual(len(f.read().splitlines()), 3)


class NoTestWritesTheRealLog(unittest.TestCase):
    def test_a_test_that_strips_my_herdr_variables_turns_the_log_off_again(self):
        # it once happened: a test dropped MY_HERDR_* (so the off switch too) and kept the real HOME.
        here = os.path.dirname(os.path.abspath(__file__))
        bad = []
        for name in sorted(os.listdir(here)):
            if not name.startswith("test_") or not name.endswith(".py") or name == "test_decision_log.py":
                continue
            with open(os.path.join(here, name), encoding="utf-8") as f:
                lines = f.read().splitlines()
            for i, line in enumerate(lines):
                near = lines[i:i + 3]
                if 'startswith(("MY_HERDR_"' in line and not (any("MY_HERDR_NO_DECISION_LOG" in l for l in near)
                                                             or "home_env(" in line):
                    bad.append(f"tests/{name}:{i + 1}")
        self.assertEqual(bad, [], "set MY_HERDR_NO_DECISION_LOG=1 again after dropping MY_HERDR_* variables")

    def test_a_test_that_drives_a_log_writer_imports_home(self):
        # it once happened: a test run plain (python -m unittest) wrote the real reports.csv. Every test file
        # that loads a writer of the decision log or reports.csv imports _home, which turns them off.
        here = os.path.dirname(os.path.abspath(__file__))
        writers = ("codex_notice", "peer_links", "decision_log", "permission_denied", "publish_gate", "remote_gate",
                   "secrets_guard", "zsh_words", "visible_agents", "shared_checkout")
        bad = []
        for name in sorted(os.listdir(here)):
            if not name.startswith("test_") or not name.endswith(".py"):
                continue
            with open(os.path.join(here, name), encoding="utf-8") as f:
                text = f.read()
            if any(w + ".py" in text or '"' + w + '"' in text for w in writers) and \
                    not re.search(r"^(import _home|from _home import)", text, re.M):
                bad.append(name)
        self.assertEqual(bad, [], "import _home (or from _home import ...) in these test files")


class Settings(unittest.TestCase):
    def test_the_permission_denied_hook_is_registered(self):
        with open(os.path.join(REPO, "claude", "settings.my-herdr.json"), encoding="utf-8") as f:
            s = json.load(f)
        cmds = [h["command"] for g in s["hooks"]["PermissionDenied"] for h in g["hooks"]]
        self.assertEqual(cmds, ['python3 -I "{{REPO}}/claude/hooks/permission_denied.py"'])


if __name__ == "__main__":
    unittest.main()

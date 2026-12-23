"""Tests of scripts/retro.py with a fake feedback folder (MY_HERDR_FEEDBACK)."""
import datetime as dt, importlib.util, os, subprocess, sys, tempfile, unittest
import _home  # noqa: F401  (the decision log and reports.csv off, also when this file runs alone)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(feedback):
    os.environ["MY_HERDR_FEEDBACK"] = feedback
    spec = importlib.util.spec_from_file_location("retro", os.path.join(ROOT, "scripts", "retro.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def isolate(r):
    """The report must not reach this machine's herdr, git checkout or plan cache: stub those readers.
    Returns the real ones, for the tests that check them with their own temp data."""
    names = ("live_terminals", "unpushed_notes", "last_pull", "plan", "committed_lines")
    real = {n: getattr(r, n) for n in names}
    r.live_terminals = lambda: None
    r.unpushed_notes = lambda repo=None: None
    r.last_pull = lambda repo=None: None
    r.plan = lambda cache=None: None
    r.committed_lines = lambda mach, name: []
    return real


def write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


class TestRetro(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fb = os.path.join(self.tmp.name, "feedback")
        self.now = dt.datetime.now()
        ago = lambda d: (self.now - dt.timedelta(days=d)).strftime("%Y-%m-%d %H:%M")
        write(os.path.join(self.fb, "personal", "frictions.md"),
              "# Frictions · personal\n\n"
              f"{ago(10)} · [annoying] · old one · (layout=my)\n"
              f"{ago(1)} · [missing] · new one without context\n"
              "2026-01-01 · [good] · old format without time · (J9)\n"
              f"{ago(1)} · [annoying] · auto (agent): `hc read t12` failed: failed · (x)\n"
              f"{ago(1)} · [annoying] · auto (agent): `hc read t34` failed: failed · (x)\n")
        write(os.path.join(self.fb, "personal", "agent-log.csv"),
              "date,terminal,name,parent,state,status,app,duration_s\n"
              "2026-12-03 10:00:00,t2,impl-x,t1,live,working,claude-code,\n"
              "2026-12-03 10:01:00,t2,impl-x,t1,live,blocked,claude-code,60\n"
              "2026-12-03 10:03:00,t2,impl-x,t1,live,working,claude-code,120\n"
              "2026-12-03 10:04:00,t2,impl-x,t1,finished,,claude-code,60\n"
              "2026-12-03 10:00:00,t3,fix-y,t1,live,working,claude-code,\n"
              "2026-12-03 10:00:10,t3,fix-y,t1,finished,,claude-code,10\n")
        # Isolate from the real machine: config (machine name) and the local live log.
        self.cfg = os.path.join(self.tmp.name, "config")
        write(os.path.join(self.cfg, "my-herdr", "machine"), "personal\n")
        self.local = os.path.join(self.tmp.name, "state", "agent-log.csv")
        self.saved = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "MY_HERDR_AGENT_LOG_CSV", "MY_HERDR_PRIVATE",
                                                     "MY_HERDR_DECISION_LOG_CSV")}
        os.environ["XDG_CONFIG_HOME"] = self.cfg
        os.environ["MY_HERDR_AGENT_LOG_CSV"] = self.local
        self.decisions = os.path.join(self.tmp.name, "state", "decision-log.csv")
        os.environ["MY_HERDR_DECISION_LOG_CSV"] = self.decisions
        os.environ.pop("MY_HERDR_PRIVATE", None)
        self.r = load(self.fb)
        self.real = isolate(self.r)

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        os.environ.pop("MY_HERDR_FEEDBACK", None)
        self.tmp.cleanup()

    def test_reads_formats_and_stable_ids(self):
        fr = self.r.frictions()
        self.assertEqual(len(fr), 5)
        self.assertEqual([f["id"] for f in fr], [f["id"] for f in self.r.frictions()])
        self.assertEqual(sum(1 for f in fr if f["type"] == "good"), 1)

    def test_resolve_removes_from_open_and_rejects_repeats(self):
        op = self.r.open_frictions()
        self.assertEqual(len(op), 4)
        p = self.r.resolve(op[0]["id"], "done in abc123")
        self.assertEqual(len(self.r.open_frictions()), 3)
        self.assertTrue(p.endswith(os.path.join("personal", "resolved.md")))
        with open(p, encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("# Resolved frictions\n\nFormat: `id · date · how`."))
        with self.assertRaises(SystemExit):
            self.r.resolve(op[0]["id"], "again")
        with self.assertRaises(SystemExit):
            self.r.resolve("zzzzzz", "x")

    def test_notice_and_mark(self):
        self.assertIn("4 new unreviewed frictions", self.r.notice())   # never a retro and the oldest is 10 days old
        write(os.path.join(self.fb, "personal", "retros.md"), f"{self.now.strftime('%Y-%m-%d %H:%M')} · 4\n")
        self.assertEqual(self.r.notice(), "")                  # everything reviewed in the last retro

    def test_local_machine_default_is_unnamed(self):
        conf = os.path.join(self.tmp.name, "conf")
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = conf
        try:
            self.assertEqual(self.r.local_machine(), "unnamed")      # no machine file
            write(os.path.join(conf, "my-herdr", "machine"), "\n")
            self.assertEqual(self.r.local_machine(), "unnamed")      # empty machine file
            write(os.path.join(conf, "my-herdr", "machine"), "server\n")
            self.assertEqual(self.r.local_machine(), "server")
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old

    def test_mark_writes_retros_md(self):
        conf = os.path.join(self.tmp.name, "conf")
        write(os.path.join(conf, "my-herdr", "machine"), "personal\n")
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = conf
        try:
            p = self.r.mark()
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old
        with open(p, encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("# Retros done\n\nFormat: `date · open`. Written by `my-retro mark`."))
        self.assertTrue(text.rstrip().endswith(" · 4"))

    def test_notice_by_count(self):
        write(os.path.join(self.fb, "personal", "retros.md"),
              f"{(self.now - dt.timedelta(days=2)).strftime('%Y-%m-%d %H:%M')} · 1\n")
        self.assertEqual(self.r.notice(), "")                  # 3 new ones from 1 day ago: neither 5 nor 7 days
        with open(os.path.join(self.fb, "personal", "frictions.md"), "a", encoding="utf-8") as f:
            for i in range(2):
                f.write(f"{self.now.strftime('%Y-%m-%d %H:%M')} · [annoying] · another {i}\n")
        self.assertIn("5 new unreviewed frictions", self.r.notice())

    def test_agents_blocks_and_deaths(self):
        ag = {k[1]: v for k, v in self.r.agents().items()}
        self.assertEqual(ag["t2"]["nblocked"], 1)
        self.assertEqual(ag["t2"]["blocked"], 120)             # duration_s of the row that FOLLOWS the block
        self.assertEqual(ag["t2"]["life"], 240)
        self.assertTrue(ag["t3"]["ended"] and ag["t3"]["life"] < 60)
        rep = self.r.report(all_=True)
        self.assertIn("1 child(ren) ended in less than 1 min", rep)
        self.assertNotIn("Repeated automatic failures", rep)   # gone with fric_auto's notes

    def test_all_shows_the_real_last_retro(self):
        write(os.path.join(self.fb, "personal", "retros.md"), "2026-12-01 09:00 · 3\n")
        rep = self.r.report(all_=True)
        self.assertIn("last retro: 2026-12-01 09:00", rep)
        self.assertNotIn("never", rep)

    def test_notice_is_a_fact(self):
        a = self.r.notice()
        self.assertIn("my-retro", a)
        self.assertNotIn("suggest", a.lower())

    def test_startup_snapshot_is_not_a_death(self):
        # point 20: rows of a snapshot (same time, no duration) are not children born and dead
        with open(os.path.join(self.fb, "personal", "agent-log.csv"), "a", encoding="utf-8") as f:
            for t in ("t7", "t8", "t9"):
                f.write(f"2026-12-03 11:00:00,{t},fix-{t},t1,live,working,claude-code,\n")
            f.write("2026-12-03 11:00:20,t7,fix-t7,t1,finished,,claude-code,20\n")
        ag = {k[1]: v for k, v in self.r.agents().items()}
        self.assertTrue(ag["t7"]["snapshot"])
        self.assertFalse(ag["t3"]["snapshot"])
        self.assertIn("1 child(ren) ended in less than 1 min", self.r.report(all_=True))

    def test_agent_log_notice(self):
        now = dt.datetime(2026, 12, 3, 20, 0)
        agent = {"address": "t2", "name": "impl-x", "state": "live", "status": "working"}
        log = {"address": "t3", "name": "agent-log", "state": "live", "status": None}
        ago = lambda h: now - dt.timedelta(hours=h)
        self.assertIn("not running", self.r.agent_log_notice([agent], ago(5), now))
        self.assertIn("5 h old", self.r.agent_log_notice([agent], ago(5), now))
        self.assertEqual(self.r.agent_log_notice([agent, log], ago(5), now), "")   # running
        self.assertEqual(self.r.agent_log_notice([agent], ago(0.5), now), "")      # stopped a moment ago
        self.assertEqual(self.r.agent_log_notice([dict(agent, status=None)], ago(5), now), "")   # no agents
        self.assertEqual(self.r.agent_log_notice(None, ago(5), now), "")            # no hc

    def test_retro_notice_once_a_day_and_not_to_children(self):
        spec = importlib.util.spec_from_file_location("ctx", os.path.join(ROOT, "claude", "hooks", "herdr_context.py"))
        c = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(c)
        marker = os.path.join(self.tmp.name, "cache", "retro-notice")
        self.assertEqual(c.retro_notice_today(True, "Feedback: x", "2026-01-03", marker), "")
        self.assertEqual(c.retro_notice_today(False, "Feedback: x", "2026-01-03", marker), "Feedback: x")
        self.assertEqual(c.retro_notice_today(False, "Feedback: x", "2026-01-03", marker), "")
        self.assertEqual(c.retro_notice_today(False, "Feedback: x", "2026-01-04", marker), "Feedback: x")
        self.assertEqual(c.retro_notice_today(False, "", "2026-01-05", marker), "")
        self.assertTrue(c.CACHE.endswith("my-herdr"))

    def test_blocks_with_time_turns_and_report(self):
        ag = {k[1]: v for k, v in self.r.agents().items()}
        self.assertEqual(ag["t2"]["blocks"], [[dt.datetime(2026, 12, 3, 10, 1), 120.0]])   # time and duration
        self.assertEqual(ag["t2"]["turns"], 2)
        self.assertFalse(ag["t2"]["done"])           # never finished a turn: no report
        with open(os.path.join(self.fb, "personal", "agent-log.csv"), "a", encoding="utf-8") as f:
            f.write("2026-12-03 10:05:00,t3,fix-y,t1,live,done,claude-code,30\n")
        self.assertTrue({k[1]: v for k, v in self.r.agents().items()}["t3"]["done"])
        rep = self.r.report(all_=True)
        self.assertIn("impl-x: 1 block(s), 2 min 00 s · at 10:01 (2 min 00 s)", rep)
        self.assertIn("Children that reported", rep)
        self.assertIn("no report", rep)
        self.assertIn("impl-x", rep.split("no report")[1])

    def test_unpushed_notes_and_last_pull(self):
        import subprocess
        repo = os.path.join(self.tmp.name, "r"); origin = os.path.join(self.tmp.name, "o.git")
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        g = lambda *a, cwd=repo: subprocess.run(["git", *a], cwd=cwd, env=env, check=True, capture_output=True, timeout=60)
        os.makedirs(repo)
        g("init", "-q", "-b", "main"); g("config", "user.email", "a@b.c"); g("config", "user.name", "a")
        g("init", "-q", "--bare", origin, cwd=self.tmp.name); g("remote", "add", "origin", origin)
        g("commit", "-q", "--allow-empty", "-m", "start"); g("push", "-qu", "origin", "main")
        self.r.unpushed_notes, self.r.last_pull = self.real["unpushed_notes"], self.real["last_pull"]
        self.assertEqual(self.r.unpushed_notes(repo), 0)
        self.assertIsNone(self.r.last_pull(repo))               # never fetched: no FETCH_HEAD
        g("commit", "-q", "--allow-empty", "-m", "fric(personal): one")
        g("commit", "-q", "--allow-empty", "-m", "something else")
        g("commit", "-q", "--allow-empty", "-m", "fric(personal): two")
        self.assertEqual(self.r.unpushed_notes(repo), 2)        # only fric ones count
        g("switch", "-qc", "feat")
        g("commit", "-q", "--allow-empty", "-m", "fric(personal): on the branch")
        self.assertEqual(self.r.unpushed_notes(repo), 2)        # fric commits go on main: main's are counted
        g("switch", "-q", "main")
        g("fetch", "-q")
        self.assertLess((dt.datetime.now() - self.r.last_pull(repo)).total_seconds(), 60)
        self.assertIsNone(self.r.unpushed_notes(self.tmp.name))  # no repo: does not break
        self.assertIn("Unpushed notes:", self.r.report(all_=True))

    def test_plan_from_cc(self):
        import json
        cc = os.path.join(self.tmp.name, "cc"); os.makedirs(cc)
        self.r.plan = self.real["plan"]
        self.assertIsNone(self.r.plan(cc))
        for n, t, p in (("t1", 100, 50), ("t2", 200, 60)):
            with open(os.path.join(cc, n + ".json"), "w") as f:
                json.dump({"v": 3 if n == "t1" else 4, "terminal": n, "t": t, "lim_5h_pct": p, "lim_7d_pct": p + 1, "cost_usd": 1.5, "ctx_pct": 3}, f)
        with open(os.path.join(cc, "t3.json"), "w") as f:   # old snapshot version: ignored
            json.dump({"v": 2, "terminal": "t3", "t": 300, "lim_5h_pct": 99, "coste_usd": 9}, f)
        with open(os.path.join(cc, "broken.json"), "w") as f:
            f.write("{not json")
        pl = self.r.plan(cc)
        self.assertEqual((pl["5h"], pl["7d"]), (60, 61))          # the newest v3 snapshot
        self.assertEqual(sorted(pl["terminals"]), ["t1", "t2"])
        self.assertEqual(pl["terminals"]["t1"]["cost"], 1.5)

    HEAD = "date,terminal,name,parent,state,status,app,duration_s\n"
    NEW1 = "2026-12-04 09:00:00,t9,impl-z,t1,live,working,claude-code,\n"
    NEW2 = "2026-12-04 09:05:00,t9,impl-z,t1,finished,,claude-code,300\n"

    def git_repo(self):
        repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(repo)
        self.fb = os.path.join(repo, "feedback")
        for c in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
            subprocess.run(["git", "-C", repo] + c, check=True, timeout=60)
        write(os.path.join(self.fb, "personal", "agent-log.csv"), self.HEAD + "2026-12-03 10:00:00,t2,impl-x,t1,live,working,claude-code,\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True, timeout=60)
        subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "init"], check=True, timeout=60)
        self.r = load(self.fb)
        isolate(self.r)
        self.r.NOTES = repo
        return repo

    def test_local_rows_are_read_without_duplicates(self):
        write(self.local, self.HEAD + self.NEW1)
        header, rows = self.r.log_rows("personal")
        self.assertEqual(len(rows), 7)   # 6 tracked + 1 local
        write(self.local, open(os.path.join(self.fb, "personal", "agent-log.csv")).read() + self.NEW1)   # tracked rows repeated
        self.assertEqual(len(self.r.log_rows("personal")[1]), 7)
        self.assertEqual(self.r.last_row("personal"), dt.datetime(2026, 12, 4, 9, 0, 0))

    def test_sync_adds_rows_once_and_commits_only_the_log(self):
        repo = self.git_repo()
        write(self.local, self.HEAD + self.NEW1)
        write(os.path.join(repo, "other.txt"), "half-done work")   # must not be committed
        self.assertEqual(self.r.sync_log(repo), (1, ""))
        self.assertEqual(self.r.sync_log(repo), (0, ""))                  # nothing lost or duplicated
        with open(self.local, "a") as f:
            f.write(self.NEW2)
        self.assertEqual(self.r.sync_log(repo), (1, ""))
        tracked = open(os.path.join(self.fb, "personal", "agent-log.csv")).read()
        self.assertEqual(tracked.count("t9"), 2)
        self.assertEqual(tracked.count("t2"), 1)
        files = subprocess.run(["git", "-C", repo, "show", "--name-only", "--format=%s", "HEAD"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout
        self.assertIn("feedback/personal/agent-log.csv", files)
        self.assertNotIn("other.txt", files)
        status = subprocess.run(["git", "-C", repo, "status", "--porcelain"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout
        self.assertEqual(status.strip(), "?? other.txt")   # the log writing does not dirty the checkout

    def test_other_machine_rows_never_leave_the_machine(self):
        # Rows written before the fix for the other linked machine's terminals stay out
        # of the report and the repo; a remote parent is kept only as "remote"
        repo = self.git_repo()
        write(self.local, self.HEAD + self.NEW1
              + "2026-12-05 10:00:00,laptop/t5f,fix-clientx,laptop/t1,live,working,claude-code,\n"
              + "2026-12-05 10:01:00,t7,impl-w,laptop/t1,live,working,claude-code,\n")
        rows = self.r.log_rows("personal")[1]
        self.assertFalse([r for r in rows if "/" in ",".join(r)])
        self.assertEqual(rows[-1][1:4], ["t7", "impl-w", "remote"])
        self.assertEqual(self.r.sync_log(repo), (2, ""))
        tracked = open(os.path.join(self.fb, "personal", "agent-log.csv")).read()
        self.assertNotIn("laptop", tracked)
        self.assertNotIn("clientx", tracked)
        self.assertIn("t7,impl-w,remote,", tracked)
        self.assertEqual(self.r.sync_log(repo), (0, ""))   # nothing duplicated on the next mark

    def test_sync_skipped_on_private_machine(self):
        repo = self.git_repo()
        write(os.path.join(self.cfg, "my-herdr", "machine"), "work\n")
        write(self.local, self.HEAD + self.NEW1)
        self.assertIn("private", self.r.sync_log(repo)[1])
        self.assertEqual(len(self.r.log_rows("work")[1]), 1)       # still read by the report

    def test_failed_commit_is_reported_and_retried(self):
        repo = self.git_repo()
        hook = os.path.join(repo, ".git", "hooks", "pre-commit")
        write(hook, "#!/bin/sh\necho nope >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        write(self.local, self.HEAD + self.NEW1)
        n, problem = self.r.sync_log(repo)
        self.assertEqual(n, 1)
        self.assertIn("git commit failed", problem)
        self.assertIn("nope", problem)
        os.remove(hook)
        self.assertEqual(self.r.sync_log(repo), (0, ""))   # nothing new, but the dirty file is committed now
        status = subprocess.run(["git", "-C", repo, "status", "--porcelain"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout
        self.assertEqual(status.strip(), "")
        self.assertEqual(open(os.path.join(self.fb, "personal", "agent-log.csv")).read().count("t9"), 1)

    def test_sync_only_on_default_branch(self):
        repo = self.git_repo()
        subprocess.run(["git", "-C", repo, "checkout", "-q", "-b", "feature"], check=True, timeout=60)
        write(self.local, self.HEAD + self.NEW1)
        n, problem = self.r.sync_log(repo)
        self.assertEqual(n, 0)
        self.assertIn("default branch", problem)
        self.assertNotIn("t9", open(os.path.join(self.fb, "personal", "agent-log.csv")).read())
        subprocess.run(["git", "-C", repo, "checkout", "-q", "main"], check=True, timeout=60)
        self.assertEqual(self.r.sync_log(repo), (1, ""))   # the next mark retries

    def test_sync_override_is_the_tracked_file(self):
        repo = self.git_repo()
        os.environ["MY_HERDR_AGENT_LOG_CSV"] = os.path.join(self.fb, "personal", "agent-log.csv")
        self.assertEqual(self.r.sync_log(repo), (0, ""))
        self.assertEqual(len(self.r.log_rows("personal")[1]), 1)

    def test_sync_tracked_file_without_trailing_newline(self):
        repo = self.git_repo()
        p = os.path.join(self.fb, "personal", "agent-log.csv")
        write(p, open(p).read().rstrip("\n"))
        subprocess.run(["git", "-C", repo, "commit", "-qam", "strip newline"], check=True, timeout=60)
        write(self.local, self.HEAD + self.NEW1)
        self.assertEqual(self.r.sync_log(repo), (1, ""))
        lines = open(p).read().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[2].startswith("2026-12-04 09:00:00,t9"))

    PEER_HEAD = "date,terminal,peer,change,direction,count\n"
    PEER1 = "2026-12-06 09:00:00,t1,eeeeeeee.t5f,message,o,1\n"

    def test_peer_log_synced_on_personal_only(self):
        repo = self.git_repo()
        peer_local = os.path.join(os.path.dirname(self.local), "peer-log.csv")
        write(peer_local, self.PEER_HEAD + self.PEER1)
        write(self.local, self.HEAD + self.NEW1)
        for mach in ("work", "unnamed", "server"):
            write(os.path.join(self.cfg, "my-herdr", "machine"), mach + "\n")
            self.assertIn("private", self.r.sync_log(repo, name="peer-log.csv")[1])
        self.assertEqual(self.r.sync_log(repo), (1, ""))   # the agent log still syncs on server
        self.assertFalse(os.path.exists(os.path.join(self.fb, "server", "peer-log.csv")))
        write(os.path.join(self.cfg, "my-herdr", "machine"), "personal\n")
        self.assertEqual(self.r.sync_log(repo, name="peer-log.csv"), (1, ""))
        self.assertEqual(self.r.sync_log(repo, name="peer-log.csv"), (0, ""))
        with open(os.path.join(self.fb, "personal", "peer-log.csv"), encoding="utf-8") as f:
            self.assertEqual(f.read(), self.PEER_HEAD + self.PEER1)
        msg = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%s"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60).stdout.strip()
        self.assertEqual(msg, "fric(personal): peer log sync")
        os.environ["MY_HERDR_PRIVATE"] = "1"
        self.assertIn("private", self.r.sync_log(repo, name="peer-log.csv")[1])

    def test_record_mark_is_quiet_about_the_peer_log_off_personal(self):
        import contextlib, io
        repo = self.git_repo()
        write(os.path.join(os.path.dirname(self.local), "peer-log.csv"), self.PEER_HEAD + self.PEER1)
        write(os.path.join(self.cfg, "my-herdr", "machine"), "server\n")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(self.r.main(["record-mark"]), 0)
        self.assertNotIn("Peer log", out.getvalue() + err.getvalue())
        write(os.path.join(self.cfg, "my-herdr", "machine"), "personal\n")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(self.r.main(["record-mark"]), 0)
        self.assertIn("Peer log: 1 new row(s) synced to feedback/personal/peer-log.csv", out.getvalue())

    def test_startup_notice_keeps_the_prefix(self):
        self.assertTrue(self.r.notice().startswith("Feedback: "))   # triggers the retro skill

    def test_resolve_several_ids_and_split_ids(self):
        op = self.r.open_frictions()
        a, b = op[0]["id"], op[1]["id"]
        self.assertEqual(self.r.split_ids([a, b, "fixed in abc"]), ([a, b], "fixed in abc"))   # the last one is "how"
        with self.assertRaises(SystemExit):
            self.r.main(["resolve", a, "456defg", "fixed"])                   # a mistyped id fails, a stays open
        self.assertEqual(len(self.r.open_frictions()), 4)
        with self.assertRaises(SystemExit):
            self.r.resolve([a, "zzzzzz"], "x")                                  # all or nothing
        self.assertEqual(len(self.r.open_frictions()), 4)
        self.r.main(["resolve", a, b, "PR #1"])
        self.assertEqual(len(self.r.open_frictions()), 2)
        with self.assertRaises(SystemExit):
            self.r.resolve([b, op[2]["id"]], "again")                           # one already resolved: nothing written
        self.assertEqual(len(self.r.open_frictions()), 2)

    def test_cause_file_last_line_wins_and_groups_the_report(self):
        op = self.r.open_frictions()
        a, b = op[0]["id"], op[1]["id"]
        p = self.r.cause("node-path-wsl", [a, b])
        self.assertEqual(p, [os.path.join(self.fb, "personal", "causes.md")])
        with open(p[0], encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("# Causes of frictions\n\nFormat: `id · cause · date`."))
        self.assertRegex(text, f"{a} · node-path-wsl · {dt.date.today().isoformat()} \\d\\d:\\d\\d:\\d\\d\n")
        self.r.main(["cause", "zsh-words", b])
        self.assertEqual(self.r.causes(), {a: "node-path-wsl", b: "zsh-words"})
        # Given back (b, then a, then b again within a second): never an earlier line repeated, which fric and
        # git would drop as already there.
        self.r.cause("node-path-wsl", [b]); self.r.cause("zsh-words", [b])
        with open(p[0], encoding="utf-8") as f:
            lines = [l for l in f.read().splitlines() if l.startswith(b)]
        self.assertEqual(len(lines), len(set(lines)), lines)
        self.assertEqual(self.r.causes()[b], "zsh-words")
        for bad in ("Node_Path", "-x", "a b"):
            with self.assertRaises(SystemExit):
                self.r.cause(bad, [a])
        with self.assertRaises(SystemExit):
            self.r.cause("x", ["zzzzzz"])
        rep = self.r.report(all_=True)
        self.assertIn("## Open, by cause", rep)
        self.assertIn("### node-path-wsl (1)", rep)
        self.assertIn("### zsh-words (1)", rep)
        self.assertIn("### no cause yet (2)", rep)
        self.assertLess(rep.index("### zsh-words"), rep.index("### no cause yet"))   # without a cause: last
        self.assertIn(f"`{a}` ", rep)

    def test_resolve_is_all_or_nothing_across_machines(self):
        write(os.path.join(self.fb, "work", "frictions.md"), f"{self.now.strftime('%Y-%m-%d %H:%M')} · [annoying] · on work · (x)\n")
        work = os.path.join(self.fb, "work", "resolved.md")
        write(work, "# Resolved frictions\n\n")
        a = self.r.open_frictions()[0]["id"]
        w = [f for f in self.r.open_frictions() if f["mach"] == "work"][0]["id"]
        os.chmod(work, 0o444)
        try:
            if os.access(work, os.W_OK):
                self.skipTest("read-only files are still writable here (running as root?)")
            with self.assertRaises(SystemExit) as e:
                self.r.resolve([a, w], "fixed")
        finally:
            os.chmod(work, 0o644)
        self.assertIn("nothing was recorded", str(e.exception))
        self.assertFalse(os.path.exists(os.path.join(self.fb, "personal", "resolved.md")))   # put back as it was
        self.assertIn(a, [f["id"] for f in self.r.open_frictions()])

    def test_open_count_series(self):
        write(os.path.join(self.fb, "personal", "retros.md"), "# Retros done\n\n2026-12-03 20:17 · 1\n2026-12-07 01:23 · 19\n")
        write(os.path.join(self.fb, "work", "retros.md"), "2026-12-05 01:08 · 10\n")
        self.assertIn("- Open at each retro: 1 (12-03) → 10 (12-05) → 19 (12-07)", self.r.report())

    def test_cli_words(self):
        self.assertEqual(self.r.main(["marcar"]), 2)      # old subcommands are gone (clean cut)
        self.assertEqual(self.r.main(["notice"]), 0)


class TestSignals(unittest.TestCase):
    """The Denials section, the decision log's sync and the Agents section's real reports."""
    WORK = ("date,terminal,name,parent,state,status,app,duration_s\n"
            "2026-12-10 09:00:00,t2,impl-x,t1,live,working,claude-code,\n"
            "2026-12-10 11:00:00,t2,impl-x,t1,live,idle,claude-code,7200\n")   # 2 h of work
    ROWS = ("2026-12-10T09:10:00,t2,publish_gate,push,ask\n"
            "2026-12-10T09:11:30,t2,publish_gate,push,ask\n"      # 90 s later, same terminal: a repeat
            "2026-12-10T09:30:00,t2,publish_gate,push,ask\n"      # far apart: not a repeat
            "2026-12-10T09:31:00,t5,publish_gate,push,ask\n"      # another terminal: not a repeat
            "2026-12-10T10:00:00,t2,auto-mode,irreversible-local-destruction,deny\n"
            "bad,row\n"
            "2026-12-10T10:01:00,t2,impl-acme,/home/x/secret,deny\n"   # not a decision-log row: dropped
            '"2026-12-10T10:02:00,t2",zsh_words,zsh-words,deny\n'       # four fields that join into a valid row: dropped
            "2026-12-10T13:00:00,t2,zsh_words,zsh-words,deny\n")      # after "now": not counted

    HEAD, tearDown, git_repo = TestRetro.HEAD, TestRetro.tearDown, TestRetro.git_repo

    def setUp(self):
        TestRetro.setUp(self)
        write(os.path.join(self.fb, "personal", "agent-log.csv"), self.WORK)

    def section(self):
        return "\n".join(self.r.denials_section(None, dt.datetime(2026, 12, 10, 12)))

    def test_counts_rates_and_repeats(self):
        write(self.decisions, self.ROWS)
        s = self.section()
        self.assertIn("## Denials", s)
        self.assertIn("5 in 2.0 h of agent work (250.0 per 100 h)", s)
        self.assertIn("publish_gate · push · ask: 4, 200.0 per 100 h, 1 repeat(s) within 120 s", s)
        self.assertIn("auto-mode · irreversible-local-destruction · deny: 1, 50.0 per 100 h", s)
        self.assertIn("deny rules and the prompts the user declined", s)
        self.assertIn("## Denials", self.r.report(all_=True))

    def test_since_the_last_retro(self):
        write(self.decisions, self.ROWS)
        s = "\n".join(self.r.denials_section(dt.datetime(2026, 12, 10, 9, 45), dt.datetime(2026, 12, 10, 12)))
        self.assertIn("1 in 1.2 h of agent work", s)
        self.assertNotIn("publish_gate", s)

    def test_missing_log_warns_only_after_enough_work(self):
        self.assertNotIn("is the log written", self.section())   # 2 h with no deny or ask: normal
        write(os.path.join(self.fb, "personal", "agent-log.csv"),
              "date,terminal,name,parent,state,status,app,duration_s\n2026-12-10 00:00:00,t2,impl-x,t1,live,working,claude-code,\n"
              "2026-12-10 11:00:00,t2,impl-x,t1,live,idle,claude-code,39600\n")   # 11 h
        self.assertIn("agents worked 11.0 h but there are no decision rows: is the log written?", self.section())
        write(self.decisions, "")   # the log exists, with no denial: no warning
        s = self.section()
        self.assertNotIn("is the log written", s)
        self.assertIn("none.", s)
        os.remove(self.decisions)
        write(os.path.join(self.fb, "personal", "agent-log.csv"), "date,terminal,name,parent,state,status,app,duration_s\n")
        self.assertNotIn("is the log written", self.section())   # no work: nothing to expect

    def test_decision_log_syncs_headerless_and_never_from_a_private_machine(self):
        repo = self.git_repo()
        write(self.decisions, self.ROWS)
        self.assertEqual(self.r.sync_log(repo, name="decision-log.csv"), (6, ""))   # the two broken rows are never synced
        self.assertEqual(self.r.sync_log(repo, name="decision-log.csv"), (0, ""))
        with open(os.path.join(self.fb, "personal", "decision-log.csv"), encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("2026-12-10T09:10:00,t2,publish_gate,push,ask\n"), text)   # no header
        with open(self.decisions, "a", encoding="utf-8") as f:
            f.write("2026-12-10T10:30:00,t2,zsh_words,zsh-words,deny\n")
        self.assertEqual(self.r.sync_log(repo, name="decision-log.csv"), (1, ""))
        msg = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%s"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60).stdout.strip()
        self.assertEqual(msg, "fric(personal): decision log sync")
        for mach in ("work", "unnamed"):
            write(os.path.join(self.cfg, "my-herdr", "machine"), mach + "\n")
            self.assertIn("private", self.r.sync_log(repo, name="decision-log.csv")[1])
            self.assertFalse(os.path.exists(os.path.join(self.fb, mach, "decision-log.csv")))

    def test_equal_rows_in_one_second_are_two(self):
        write(self.decisions, "2026-12-10T09:10:00,t2,publish_gate,push,ask\n" * 2)
        self.assertIn("publish_gate · push · ask: 2", self.section())

    def test_valid_accepts_every_decision_log_hook(self):
        sys.path.insert(0, os.path.join(ROOT, "claude", "hooks"))
        try:
            import decision_log
        finally:
            sys.path.remove(os.path.join(ROOT, "claude", "hooks"))
        env = {"HC_TERMINAL_ID": "t12"}
        for hook in sorted(decision_log.HOOKS) + ["unknown"]:   # an unknown hook is written as "other"
            for decision in ("deny", "ask"):
                line = decision_log.row(hook, "some-rule", decision, env, now=0).rstrip("\n")
                self.assertTrue(self.r.VALID[self.r.DECISION_LOG].fullmatch(line), line)
        for kind in decision_log.REPORT_KINDS:
            self.assertTrue(self.r.VALID[self.r.REPORTS].fullmatch("2026-12-10T09:00:00,t12," + kind), kind)

    def test_a_report_before_the_last_retro_counts(self):
        write(os.path.join(self.fb, "personal", "retros.md"), "2026-12-10 09:15 · 0\n")
        write(os.path.join(self.fb, "personal", "agent-log.csv"),
              "date,terminal,name,parent,state,status,app,duration_s\n"
              "2026-12-10 09:00:00,t2,impl-x,t1,live,working,claude-code,\n"
              "2026-12-10 09:20:00,t2,impl-x,t1,live,done,claude-code,1200\n"     # one turn across the retro
              "2026-12-10 09:30:00,t2,impl-x,t1,finished,,claude-code,600\n"
              "2026-12-10 09:00:00,t3,fix-y,t1,live,working,claude-code,\n"
              "2026-12-10 09:30:00,t3,fix-y,t1,finished,,claude-code,1800\n")      # never reported
        write(os.path.join(os.path.dirname(self.decisions), "reports.csv"), "2026-12-10T09:10:00,t2,hc-send\n")
        rep = self.r.report()
        self.assertIn("1 of 2", rep)
        self.assertIn("ended with no report (approx.: a send counts only when read without doubt): fix-y ·", rep)

    def test_a_reused_terminal_id_gets_only_its_own_reports(self):
        log = ("date,terminal,name,parent,state,status,app,duration_s\n"
               "2026-12-10 09:00:00,t2,impl-a,t1,live,working,claude-code,\n"
               "2026-12-10 09:20:00,t2,impl-a,t1,finished,,claude-code,1200\n"
               "2026-12-10 10:00:00,t2,impl-b,t1,live,working,claude-code,\n"
               "2026-12-10 10:20:00,t2,impl-b,t1,finished,,claude-code,1200\n")
        reports = os.path.join(os.path.dirname(self.decisions), "reports.csv")
        line = "ended with no report (approx.: a send counts only when read without doubt): "
        write(os.path.join(self.fb, "personal", "agent-log.csv"), log)
        for at, silent in (("09:10", "impl-b"), ("10:10", "impl-a")):   # the first child reported, then the second
            write(reports, f"2026-12-10T{at}:00,t2,hc-send\n")
            rep = self.r.report(all_=True)
            self.assertIn("2 agent sessions", rep)
            self.assertIn("1 of 2", rep)
            self.assertIn(line + silent + " ·", rep)

    def test_reports_codex_and_probe_children(self):
        write(os.path.join(self.fb, "personal", "agent-log.csv"),
              "date,terminal,name,parent,state,status,app,duration_s\n"
              "2026-12-10 09:00:00,t2,impl-x,t1,live,working,claude-code,\n"
              "2026-12-10 09:10:00,t2,impl-x,t1,live,done,claude-code,600\n"
              "2026-12-10 09:20:00,t2,impl-x,t1,finished,,claude-code,600\n"       # done, but no report row
              "2026-12-10 09:00:01,t4,review-y,t1,live,working,codex,\n"
              "2026-12-10 09:30:00,t4,review-y,t1,finished,,codex,1800\n"          # REPORT-END row
              "2026-12-10 09:00:02,t6,probe-1,t1,live,working,claude-code,\n"
              "2026-12-10 09:00:10,t6,probe-1,t1,finished,,claude-code,10\n"        # fast on purpose
              "2026-12-10 09:00:03,t7,test-a,t1,live,working,claude-code,\n"
              "2026-12-10 09:00:10,t7,test-a,t1,finished,,claude-code,10\n"
              "2026-12-10 09:00:04,t8,fix-z,t1,live,working,claude-code,\n"
              "2026-12-10 09:00:10,t8,fix-z,t1,finished,,claude-code,10\n")        # a real death
        write(os.path.join(os.path.dirname(self.decisions), "reports.csv"),
              "2026-12-10T09:29:00,t4,report-end\n2026-12-10T09:00:05,t6,hc-send\n2026-12-10T09:06:00,t9,other\n"
              "2026-12-10T09:30:00,t8,hc-send\n")   # t8's id, after that child ended: not its report
        rep = self.r.report(all_=True)
        self.assertIn("5 agent sessions (claude-code 4, codex 1), 5 of them children", rep)
        self.assertIn("Children that reported (an hc send to their parent or a REPORT-END", rep)
        self.assertIn("2 of 5", rep)
        self.assertIn("ended with no report (approx.: a send counts only when read without doubt): impl-x, test-a, fix-z ·", rep)
        self.assertIn("1 child(ren) ended in less than 1 min (failed at start-up?): fix-z", rep)


class TestWatch(unittest.TestCase):
    """Fixes under watch: notes before and since the latest fix of a cause, per hour of agent work."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fb = os.path.join(self.tmp.name, "feedback")
        self.cfg = os.path.join(self.tmp.name, "config")
        write(os.path.join(self.cfg, "my-herdr", "machine"), "personal\n")
        self.saved = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "MY_HERDR_AGENT_LOG_CSV",
                                                     "MY_HERDR_DECISION_LOG_CSV")}
        os.environ["XDG_CONFIG_HOME"] = self.cfg
        os.environ["MY_HERDR_AGENT_LOG_CSV"] = os.path.join(self.tmp.name, "state", "agent-log.csv")
        os.environ["MY_HERDR_DECISION_LOG_CSV"] = os.path.join(self.tmp.name, "state", "decision-log.csv")
        self.now = dt.datetime.now().replace(second=0, microsecond=0)
        self.r = load(self.fb)
        isolate(self.r)

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        os.environ.pop("MY_HERDR_FEEDBACK", None)
        self.tmp.cleanup()

    def at(self, hours):
        return (self.now - dt.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")

    def setup_cause(self, notes, fixed_h, work_after_h, mach="personal"):
        """notes: hours ago of each note of cause c; the first is resolved fixed_h hours ago; a fake agent
        works work_after_h hours after the fix and 2 h before it."""
        lines = [f"{self.at(h)} · [annoying] · note {i} · (x)" for i, h in enumerate(notes)]
        write(os.path.join(self.fb, mach, "frictions.md"), "\n".join(lines) + "\n")
        ids = [self.r.fid(l) for l in lines]
        write(os.path.join(self.fb, mach, "causes.md"), "".join(f"{i} · node-path-wsl · 2026-12-11 10:00:00\n" for i in ids))
        write(os.path.join(self.fb, mach, "resolved.md"), f"{ids[0]} · {self.at(fixed_h)} · PR #1\n")
        fix = self.now - dt.timedelta(hours=fixed_h)
        row = lambda t, s, d: f"{t.strftime('%Y-%m-%d %H:%M:%S')},t9,impl,t1,live,{s},claude-code,{d}\n"
        b0 = fix - dt.timedelta(hours=3)
        a0 = fix + dt.timedelta(minutes=1)
        log = ("date,terminal,name,parent,state,status,app,duration_s\n"
               + row(b0, "working", "") + row(b0 + dt.timedelta(hours=2), "idle", 7200)
               + row(a0, "working", 60) + row(a0 + dt.timedelta(hours=work_after_h), "done", work_after_h * 3600))
        write(os.path.join(self.fb, "personal", "agent-log.csv"), log)
        return self.r.watch_rows()

    def test_quiet(self):
        rows = self.setup_cause([30], fixed_h=24, work_after_h=6)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["cause"], r["mach"], r["state"], r["before"], r["after"], r["fixes"]), ("node-path-wsl", "personal", "quiet", 1, 0, 1))
        self.assertAlmostEqual(r["h_before"], 2.0)
        self.assertAlmostEqual(r["h_after"], 6.0)

    def test_watching(self):
        self.assertEqual(self.setup_cause([30], fixed_h=24, work_after_h=2)[0]["state"], "watching")

    def test_recurred_and_shown_in_the_report(self):
        rows = self.setup_cause([30, 3], fixed_h=24, work_after_h=6)
        self.assertEqual((rows[0]["state"], rows[0]["after"]), ("recurred", 1))
        rep = self.r.report()
        self.assertIn("## Fixes under watch", rep)
        self.assertIn("| node-path-wsl | ", rep)
        self.assertIn("1 (0.17/h of 6.0 h) | **recurred** |", rep)
        self.assertIn("Fixes checked: 0 quiet, 1 recurred, 0 watching.", rep)

    def test_hours_are_split_at_the_fix(self):
        # One working stretch from 5 h before the fix to 1 h after: 5 h before, 1 h since (watching, not quiet).
        self.setup_cause([30], fixed_h=24, work_after_h=0)
        fix = self.now - dt.timedelta(hours=24)
        t = lambda h: (fix + dt.timedelta(hours=h)).strftime("%Y-%m-%d %H:%M:%S")
        write(os.path.join(self.fb, "personal", "agent-log.csv"), "date,terminal,name,parent,state,status,app,duration_s\n"
              f"{t(-5)},t9,impl,t1,live,working,claude-code,\n{t(1)},t9,impl,t1,live,done,claude-code,21600\n")
        r = self.r.watch_rows()[0]
        self.assertAlmostEqual(r["h_before"], 5.0)
        self.assertAlmostEqual(r["h_after"], 1.0)
        self.assertEqual(r["state"], "watching")

    def test_rows_per_machine_with_its_own_hours(self):
        # A work-only cause is not "quiet" from personal's hours: the work log stays on that machine.
        rows = self.setup_cause([30], fixed_h=24, work_after_h=6, mach="work")   # personal's log has 6 h
        self.assertEqual([(r["mach"], r["h_after"], r["state"]) for r in rows], [("work", 0.0, "watching")])

    def test_a_note_still_open_from_before_the_fix_is_a_recurrence(self):
        # The fix landed, the problem came back (note 30 h ago), and the original note was closed only 24 h ago:
        # the newer note is dated before that close but still open, so the cause recurred.
        self.setup_cause([60, 30], fixed_h=24, work_after_h=6)
        r = self.r.watch_rows()[0]
        self.assertEqual((r["state"], r["after"], r["open"], r["fixes"]), ("recurred", 0, 1, 1))
        self.assertIn("+ 1 still open from before | **recurred** |", self.r.report())
        ids = [f["id"] for f in self.r.frictions()]
        with open(os.path.join(self.fb, "personal", "resolved.md"), "a", encoding="utf-8") as f:
            f.write(f"{ids[1]} · {self.at(20)} · PR #2\n")            # closed by a second fix: watched from that one
        r = self.r.watch_rows()[0]
        self.assertEqual((r["fixed"], r["state"], r["open"], r["fixes"]), (self.now - dt.timedelta(hours=20), "watching", 0, 2))   # 2 h of work since

    def test_old_fixes_are_not_watched(self):
        self.assertEqual(self.setup_cause([24 * 20], fixed_h=24 * 15, work_after_h=6), [])


if __name__ == "__main__":
    unittest.main()

import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import re  # noqa: E402
import tempfile  # noqa: E402
import agent_log  # noqa: E402
from agent_log import AgentLog, safe_name, osc7577, last_state  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "hc-events.jsonl")


def run(lines, t0=1000.0, step=1.0):
    log = AgentLog()
    rows = []
    for i, l in enumerate(lines):
        rows += log.line(l, t0 + i * step, "F%d" % i)
    return rows


class TestAgentLog(unittest.TestCase):
    def test_local_path_is_outside_the_repo(self):
        saved = {k: os.environ.pop(k, None) for k in ("MY_HERDR_AGENT_LOG_CSV", "XDG_STATE_HOME")}
        try:
            os.environ["XDG_STATE_HOME"] = "/x/state"
            self.assertEqual(agent_log.local_path(), os.path.join("/x/state", "my-herdr", "agent-log.csv"))   # \ on Windows
            os.environ["MY_HERDR_AGENT_LOG_CSV"] = "/y/log.csv"
            self.assertEqual(agent_log.local_path(), "/y/log.csv")
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def test_real_dump(self):
        with open(FIXTURE) as f:
            lines = f.read().splitlines()
        rows = run(lines)
        by = {}
        for r in rows:
            by.setdefault(r[1], []).append(r)
        # our terminal (my.owner): visible name, born live and ends finished, no status
        a = by["t1n"]
        # "bt-a" is not a known role: stored as a short hash, not in clear
        self.assertEqual([(r[3], r[4], r[5]) for r in a], [("t1h", "finished", "")])
        self.assertRegex(a[0][2], r"^#[0-9a-f]{6}$")
        # terminal without the label: no name
        self.assertEqual(by["t1p"][0][2], "")
        # agent with status working: a single row even if the event arrives twice
        self.assertEqual([r[5] for r in by["t1j"]], ["working"])
        self.assertEqual(by["t1j"][0][6], "claude-code")
        # never mixed: state only live/finished; status never live/finished
        for r in rows:
            self.assertIn(r[4], ("live", "finished"))
            self.assertNotIn(r[5], ("live", "finished"))
        self.assertEqual(len(rows[0]), 8)

    def test_no_sensitive_data(self):
        with open(FIXTURE) as f:
            text = f.read()
        for bad in ("cwd", "argv", "/home/", "screen", "title\":\""):
            self.assertNotIn(bad, text)

    def test_changes_and_duration(self):
        L = [
            '{"terminals":[{"address":"t9","state":"live","status":{"state":"working","app":"claude-code"},"labels":{"my.owner":"t1"},"name":"impl-x","parent":"t1","cwd":"/secret"}]}',
            '{"method":"event","params":{"type":"status","terminal":"t9","data":{"status":{"state":"working","app":"claude-code"}}}}',
            '{"method":"event","params":{"type":"status","terminal":"t9","data":{"status":{"state":"blocked","app":"claude-code","msg":"secret"}}}}',
            '{"method":"event","params":{"type":"finished","terminal":"t9","data":{"exit_code":0}}}',
            '{"method":"event","params":{"type":"removed","terminal":"t9","data":{}}}',
        ]
        rows = run(L, step=5)
        self.assertEqual(rows, [
            ["F0", "t9", "impl-x", "t1", "live", "working", "claude-code", ""],
            ["F2", "t9", "impl-x", "t1", "live", "blocked", "claude-code", 10],
            ["F3", "t9", "impl-x", "t1", "finished", "blocked", "claude-code", 5],
        ])

    def test_other_machine_is_not_recorded(self):
        # the other linked machine's terminals ("<machine>/<t>") never enter this log;
        # a local terminal whose parent is there keeps only that the parent is remote
        L = [
            '{"terminals":[{"address":"laptop/t5f","state":"live","status":{"state":"working","app":"claude-code"},'
            '"labels":{"my.owner":"laptop/t1"},"name":"fix-clientx","parent":"laptop/t1"}]}',
            '{"method":"event","params":{"type":"status","terminal":"laptop/t5f","data":{"status":{"state":"done","app":"claude-code"}}}}',
            '{"method":"event","params":{"type":"finished","terminal":"laptop/t5f","data":{"exit_code":0}}}',
            '{"method":"event","params":{"type":"created","terminal":"t9","data":{"address":"t9","state":"live","name":"impl-x",'
            '"parent":"laptop/t1","labels":{"my.owner":"laptop/t1"},"status":{"state":"working","app":"claude-code"}}}}',
        ]
        self.assertEqual(run(L), [["F3", "t9", "impl-x", "remote", "live", "working", "claude-code", ""]])

    def test_old_label_is_not_ours(self):
        L = ['{"terminals":[{"address":"t9","state":"live","status":{"state":"working","app":"a"},"labels":{"mi.owner":"t1"},"name":"impl-x"}]}']
        self.assertEqual(run(L)[0][2], "")   # clean cut: mi.owner is not migrated (glossary §8)

    def test_garbage_and_no_label(self):
        self.assertEqual(run(["not json", "[]", "{}", '{"method":"heartbeat","params":{"seq":1}}']), [])
        L = ['{"method":"event","params":{"type":"created","terminal":"t5","data":{"address":"t5","name":"private","state":"live","status":{"state":"idle","app":"a"}}}}']
        self.assertEqual(run(L)[0][2], "")

    def test_restart_does_not_repeat_the_snapshot(self):
        # point 20: at start-up, the initial snapshot only records what changed while it was not running
        snap = ('{"terminals":[{"address":"t9","state":"live","status":{"state":"working","app":"claude-code"},'
                '"labels":{"my.owner":"t1"},"name":"impl-x","parent":"t1"},'
                '{"address":"t8","state":"live","status":{"state":"blocked","app":"claude-code"},"labels":{"my.owner":"t1"},"name":"fix-y"}]}')
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.csv")
            with open(p, "w") as f:
                f.write("date,terminal,name,parent,state,status,app,duration_s\n"
                        "2026-12-03 10:00:00,t9,impl-x,t1,live,idle,claude-code,\n"
                        "2026-12-03 10:00:05,t9,impl-x,t1,live,working,claude-code,5\n"
                        "2026-12-03 10:00:05,t8,fix-y,t1,live,working,claude-code,\n")
            previous = last_state(p)
        self.assertEqual(previous["t9"][:2], ("live", "working"))
        log = AgentLog()
        log.prime(previous)
        t0 = previous["t8"][2]
        rows = log.line(snap, t0 + 30, "F")
        self.assertEqual(rows, [["F", "t8", "fix-y", "", "live", "blocked", "claude-code", 30]])
        self.assertEqual(last_state("/does/not/exist.csv"), {})

    def test_write_header(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x", "agent-log.csv")
            agent_log.write(p, [["F", "t1", "", "", "live", "working", "a", ""]])
            with open(p) as f:
                self.assertEqual(f.readline().strip(), "date,terminal,name,parent,state,status,app,duration_s")

    def test_paths(self):
        self.assertTrue(agent_log.CONF.endswith(os.path.join("my-herdr", "machine")))
        self.assertTrue(agent_log.SALT.endswith(os.path.join("my-herdr", "agent-log-salt")))

    def test_newer_roles(self):
        for n in ("rev-guardian", "sintesis-b", "prep-windows", "reviewer-2", "review-x", "agent-log", "watch",
                  "batch-a", "triage", "test-x", "synthesis-b"):
            self.assertEqual(safe_name(n), n)

    def test_osc7577(self):
        import base64, hashlib
        s = osc7577("tok", 42, ["python3", "-I", "/r/scripts/agent_log.py"], "/r", now=100)
        self.assertTrue(s.startswith("\x1b]7577;pid=42:time=100:argv=") and s.endswith("\x07"))
        body, mac = s[len("\x1b]7577;"):-1].rsplit(":mac=", 1)
        self.assertEqual(mac, hashlib.sha256(f"{body}:tok".encode()).hexdigest())
        argv = body.split(":argv=")[1].split(":cwd=")[0].split(",")
        self.assertEqual([base64.b64decode(a).decode() for a in argv], ["python3", "-I", "/r/scripts/agent_log.py"])
        self.assertEqual(base64.b64decode(body.split(":cwd=")[1]).decode(), "/r")


class TestStartFromTheHook(unittest.TestCase):
    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ctx", os.path.join(os.path.dirname(HERE), "claude", "hooks", "herdr_context.py"))
        self.c = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.c)

    def test_what_to_do(self):
        live = {"address": "t34", "name": "agent-log", "state": "live"}
        running = lambda a: {"foreground": {"name": "python3", "argv": ["python3", "-I", "/r/scripts/agent_log.py"]}}
        shell = lambda a: {"foreground": {"name": "zsh", "argv": ["-zsh"]}}
        self.assertEqual(self.c.agent_log_todo([]), "start")
        self.assertEqual(self.c.agent_log_todo([dict(live, state="finished")]), "start")
        self.assertEqual(self.c.agent_log_todo([dict(live, name="bitacora")]), "start")   # the old terminal is not ours
        self.assertEqual(self.c.agent_log_todo([live], running), "")
        self.assertEqual(self.c.agent_log_todo([live], shell), "restart")
        self.assertEqual(self.c.agent_log_todo([live], lambda a: {}), "")   # no data: leave it alone
        # Native Windows: hc names the program with its extension (what herdr restores after a restart).
        pwsh = lambda a: {"foreground": {"name": "pwsh.exe", "argv": ["C:\\pwsh.exe", "-NoExit", "-Command", "prompt hook"]}}
        self.assertEqual(self.c.agent_log_todo([live], pwsh), "restart")
        py = lambda a: {"foreground": {"name": "python.exe", "argv": ["python.exe", "-I", "D:\\r\\scripts\\agent_log.py"]}}
        self.assertEqual(self.c.agent_log_todo([live], py), "")

    def test_command(self):
        o = self.c.agent_log_command()
        self.assertEqual(o[:8], ["hc", "run", "--bg", "--keep", "--no-parent", "--name", "agent-log", "--"])
        self.assertTrue(o[-1].endswith(os.path.join("scripts", "agent_log.py")) and o[-2] == "-I")


class TestSafeName(unittest.TestCase):
    def test_roles_in_clear(self):
        for n in ("impl-ops", "fix-privacy", "revisor", "revisor-2", "revision-fable",
                  "bitacora", "vigilar", "files-tree", "retro", "retro-orchestration"):
            self.assertEqual(safe_name(n), n)

    def test_outside_the_list_hash(self):
        for n in ("issue-142", "clientx-invoice", "vigilar-clientx", "x", "FIX-ClientX"):
            h = safe_name(n, b"salt")
            self.assertRegex(h, r"^#[0-9a-f]{6}$")
            self.assertNotIn(n.lower(), h.lower())

    def test_odd_characters_hash(self):
        # paths, spaces, capitals or very long names are never in clear even if they start with a role
        for n in ("fix-/c/Projects/ClientX", "impl-a b", "impl-" + "a" * 60, "fix-@company"):
            self.assertRegex(safe_name(n), r"^#[0-9a-f]{6}$")

    def test_hash_stable_and_salted(self):
        self.assertEqual(safe_name("issue-142", b"a"), safe_name("issue-142", b"a"))
        self.assertNotEqual(safe_name("issue-142", b"a"), safe_name("issue-142", b"b"))

    def test_private_machine(self):
        h = safe_name("fix-clientx-invoice", b"s", private=True)
        self.assertRegex(h, r"^fix-#[0-9a-f]{6}$")
        self.assertNotIn("clientx", h)
        self.assertEqual(safe_name("vigilar", b"s", private=True), "vigilar")
        self.assertEqual(safe_name("watch", b"s", private=True), "watch")
        self.assertEqual(safe_name("revisor", b"s", private=True), "revisor")
        self.assertRegex(safe_name("revisor-x", b"s", private=True), r"^revisor#[0-9a-f]{6}$")

    def test_empty(self):
        self.assertEqual(safe_name(None), "")
        self.assertEqual(safe_name(""), "")

    def test_agent_log_uses_the_filter(self):
        L = ['{"terminals":[{"address":"t7","state":"live","status":{"state":"working","app":"a"},'
             '"labels":{"my.owner":"t1"},"name":"fix-clientx","parent":"t1"}]}']
        log = AgentLog(b"s", private=True)
        row = log.line(L[0], 0.0, "F")[0]
        self.assertRegex(row[2], r"^fix-#[0-9a-f]{6}$")
        self.assertIsNone(re.search("clientx", ",".join(map(str, row))))




def snap(*terms):
    import json
    return json.dumps({"terminals": [{"address": a, "state": "live", "labels": labels} for a, labels in terms]})


def labels_ev(addr, labels):
    import json
    return json.dumps({"method": "event", "params": {"type": "labels", "terminal": addr, "data": {"labels": labels}}})


class TestPeerAudit(unittest.TestCase):
    """The peer links' audit: own terminals only, no names, my.orchestrator too."""
    K = "my.peer.eeeeeeee.t5f"

    def test_message_cut_purge_and_orchestrator(self):
        a = agent_log.PeerAudit(b"salt")
        rows = a.line(snap(("t1", {self.K: "1.o.100.100.1.3.-", "my.name": "secret-client", "my.owner": "t0"}),
                           ("laptop/t5f", {"my.peer.11111111.t1": "1.i.100.100.1.-.-"})), "D1")
        self.assertEqual(rows, [["D1", "t1", "eeeeeeee.t5f", "message", "o", 1]])   # the remote terminal: not ours
        self.assertEqual(a.line(labels_ev("t1", {self.K: "1.o.100.100.1.3.-", "my.name": "x"}), "D2"), [])   # same entry
        self.assertEqual(a.line(labels_ev("t1", {self.K: "1.i.100.104.2.-.-"}), "D3"),
                         [["D3", "t1", "eeeeeeee.t5f", "message", "i", 2]])
        self.assertEqual(a.line(labels_ev("t1", {self.K: "1.i.100.104.2.-.110"}), "D4"),
                         [["D4", "t1", "eeeeeeee.t5f", "cut", "i", 2]])
        self.assertEqual(a.line(labels_ev("t1", {self.K: "1.i.100.104.2.-.110"}), "D5"), [])
        self.assertEqual(a.line(labels_ev("t1", {self.K: "1.i.100.104.2.-.120"}), "D6"),   # cut again (a 2nd /clear)
                         [["D6", "t1", "eeeeeeee.t5f", "cut", "i", 2]])
        self.assertEqual(a.line(labels_ev("t1", {self.K: "1.o.100.130.3.4.120", "my.orchestrator": "1"}), "D7"),
                         [["D7", "t1", "eeeeeeee.t5f", "message", "o", 3], ["D7", "t1", "", "orchestrator-set", "", ""]])
        self.assertEqual(a.line(labels_ev("t1", {}), "D8"),
                         [["D8", "t1", "eeeeeeee.t5f", "purged", "", ""], ["D8", "t1", "", "orchestrator-cleared", "", ""]])
        self.assertEqual(a.line(labels_ev("laptop/t5f", {"my.orchestrator": "1"}), "D9"), [])

    def test_no_names_one_way_host_is_hashed(self):
        a = agent_log.PeerAudit(b"salt")
        rows = a.line(labels_ev("t1", {"my.peer.@lapt-secret.t5": "1.i.1.1.1.-.-", "my.peer.bad": "1.i.1.1.1.-.-",
                                        "my.peer.eeeeeeee.t6": "2.i.1.1.1.-.-"}), "D")
        self.assertEqual(len(rows), 1)
        self.assertRegex(rows[0][2], r"^@#[0-9a-f]{6}\.t5$")
        self.assertNotIn("lapt-secret", repr(rows))
        self.assertNotEqual(agent_log.PeerAudit(b"other").peer("my.peer.@lapt-secret.t5"), rows[0][2])   # salted
        # not the hash an agent named like the host gets in agent-log.csv
        self.assertNotEqual(rows[0][2].split(".")[0][1:], safe_name("lapt-secret", b"salt"))

    def test_only_terminal_addresses_of_this_machine(self):
        a = agent_log.PeerAudit(b"salt")
        lab = {self.K: "1.o.1.1.1.-.-"}
        for addr in ("laptop/t5", "t1,x\nt2", "../t1", "T1", "", "x"):
            self.assertEqual(a.line(labels_ev(addr, lab), "D"), [], addr)
            self.assertEqual(a.line(snap((addr, lab)), "D"), [], addr)

    def test_removed_terminal_and_garbage(self):
        a = agent_log.PeerAudit(b"salt")
        a.line(labels_ev("t1", {self.K: "1.o.1.1.1.-.-"}), "D")
        self.assertEqual(a.line('{"method":"event","params":{"type":"removed","terminal":"t1","data":{}}}', "D"), [])
        for bad in ("not json", "[]", '{"method":"event","params":{"type":"labels"}}', '{"terminals":[1,{"address":5}]}'):
            self.assertEqual(a.line(bad, "D"), [])

    def test_a_broken_peer_log_never_stops_the_start(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "peer-log.csv")
            good = os.path.join(d, "good.csv")
            agent_log.write(good, [["D1", "t1", "eeeeeeee.t5f", "message", "o", 1]], agent_log.PEER_COLUMNS)
            for raw in ("date,terminal,peer,change,direction,count\nD,t1,eeeeeeee.t5f,message,o,\u00b2\n".encode("utf-8"),
                        b"date,terminal,peer,change,direction,count\n\xff\xfe,t1\n",
                        b"date,terminal,peer,change\n\"D,t1\x00,x,message\n"):
                with open(p, "wb") as f:
                    f.write(raw)
                known, _ = agent_log.last_peers(good, p)   # the good file still counts
                self.assertEqual(known.get("t1", {}).get("eeeeeeee.t5f"), ("o", 1, None))

    def test_restart_records_only_what_changed(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "peer-log.csv")
            agent_log.write(p, [["D1", "t1", "eeeeeeee.t5f", "message", "o", 1],
                                ["D1", "t1", "eeeeeeee.t6", "message", "o", 1],
                                ["D2", "t1", "eeeeeeee.t6", "cut", "o", 1],
                                ["D2", "t1", "eeeeeeee.t7", "message", "i", 1],
                                ["D3", "t1", "eeeeeeee.t7", "purged", "", ""],
                                ["D3", "t2", "", "orchestrator-set", "", ""]], agent_log.PEER_COLUMNS)
            with open(p, encoding="utf-8") as f:
                self.assertEqual(f.readline().strip(), "date,terminal,peer,change,direction,count")
            later = os.path.join(d, "later.csv")   # the local file after the repo copy: it wins
            agent_log.write(later, [["D4", "t1", "eeeeeeee.t9", "message", "o", 2]], agent_log.PEER_COLUMNS)
            previous = agent_log.last_peers(p, later, os.path.join(d, "missing.csv"))
        self.assertEqual(agent_log.last_peers("/does/not/exist.csv"), ({}, {}))
        a = agent_log.PeerAudit(b"salt")
        a.prime(previous)
        rows = a.line(snap(("t1", {self.K: "1.o.1.1.1.-.-", "my.peer.eeeeeeee.t6": "1.o.1.1.1.-.5",
                                   "my.peer.eeeeeeee.t8": "1.i.1.1.1.-.-", "my.peer.eeeeeeee.t9": "1.o.1.1.2.-.-"}),
                           ("t2", {"my.orchestrator": "1"})), "S")
        self.assertEqual(rows, [["S", "t1", "eeeeeeee.t8", "message", "i", 1]])   # t5f, t6 (still cut), t2: known

    def test_peer_log_next_to_the_agent_log(self):
        saved = {k: os.environ.pop(k, None) for k in ("MY_HERDR_AGENT_LOG_CSV", "XDG_STATE_HOME")}
        try:
            # abspath on both sides: on Windows it adds the drive (C:\\x\\state\\...)
            os.environ["XDG_STATE_HOME"] = os.path.join(os.sep, "x", "state")
            self.assertEqual(agent_log.peer_path(), os.path.abspath(os.path.join(os.sep, "x", "state", "my-herdr", "peer-log.csv")))
            os.environ["MY_HERDR_AGENT_LOG_CSV"] = os.path.join(os.sep, "y", "log.csv")
            self.assertEqual(agent_log.peer_path(), os.path.abspath(os.path.join(os.sep, "y", "peer-log.csv")))
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


class TestDeclareResumeNeverCrashes(unittest.TestCase):
    def test_openers_failing_like_native_windows(self):
        # Native Windows: no /dev/tty (OSError) and fdopen(..., "a") raised ValueError, which killed the log.
        from unittest import mock

        def bad_open(*a, **k):
            raise OSError("no /dev/tty")

        def bad_fdopen(*a, **k):
            raise ValueError("Must have exactly one of read or write mode")
        with mock.patch.dict(os.environ, {"OSC7577_TOKEN": "x"}), \
                mock.patch("builtins.open", bad_open), mock.patch("os.fdopen", bad_fdopen), mock.patch("os.dup", lambda fd: fd):
            self.assertFalse(agent_log.declare_resume())


class TestEventsAreUtf8(unittest.TestCase):
    def test_bytes_cp1252_cannot_decode(self):
        # native Windows decoded hc's UTF-8 as cp1252 and died on byte 0x8f ("\u018f" ends in it).
        payload = '{"name": "\u018f \u00f1 \u2192"}\n'
        cmd = [sys.executable, "-c",
               "import sys; sys.stdout.buffer.write(%r.encode('utf-8'))" % payload]
        with agent_log.open_events(cmd) as proc:   # closes stdout and waits
            out = list(proc.stdout)
        self.assertEqual(out, [payload])

    def test_write_is_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "log.csv")
            agent_log.write(p, [["F", "t1", "\u018f\u00f1", "", "live", "working", "", ""]])
            with open(p, encoding="utf-8") as f:
                self.assertIn("\u018f\u00f1", f.read())


class Src(unittest.TestCase):
    def test_who_runs_fric(self):
        get = lambda info: (lambda t: info)
        self.assertEqual(agent_log.src({}), "user")
        self.assertEqual(agent_log.src({"CLAUDECODE": "1"}), "main")
        env = {"CLAUDECODE": "1", "HC_TERMINAL_ID": "t7"}
        self.assertEqual(agent_log.src(env, get({"address": "t7"})), "main")
        self.assertEqual(agent_log.src(env, get({"parent": "t1", "name": "review-342-codex"})), "child:review-")
        self.assertEqual(agent_log.src(env, get({"parent": "t1", "name": "watch"})), "child:watch")
        hashed = agent_log.src(env, get({"parent": "t1", "name": "acme-client"}), b"s")
        self.assertRegex(hashed, r"^child:#[0-9a-f]{6}$")                      # never the name
        def boom(t):
            raise OSError("no hc")
        self.assertEqual(agent_log.src(env, boom), "main")


class ProbeRole(unittest.TestCase):
    def test_probe_children_keep_their_name(self):
        # the probe method names its children probe-<n>; private machines keep only the prefix.
        self.assertEqual(agent_log.safe_name("probe-3"), "probe-3")
        self.assertTrue(agent_log.safe_name("probe-3", b"s", private=True).startswith("probe-#"))


if __name__ == "__main__":
    unittest.main()

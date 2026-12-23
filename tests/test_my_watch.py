"""Pure logic of "Watch agents" (herdr/mods/my-tabs/grid.js), of the blocked-agents watcher
(herdr/mods/my-tabs/blocked-watch.js) and the status-line snapshot version filter of its readers
(herdr/mods/my-watch/main.js, herdr/mods/my-tabs/plan.js). Run with node, stripping the "herdr" import and adding
stubs; without node, skipped."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from _home import home_env
from _platform import SH

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODS = os.path.join(REPO, "herdr", "mods", "my-tabs")
STUB = "const terminals = () => [], focused = () => null, openOverlay = () => null, setShared = () => null;\n" \
       "const agents = () => [], notify = () => null, playSound = () => null, setWindowTitle = () => null;\n"


MOD_STUB = "class View {}; const div = 0, svg = 0, image = 0, h_flex = 0, exec = 0;\n"


def run_js(module, body, folder=MODS):
    """Loads the module without its imports and runs body (JS that leaves the result in `res`)."""
    with open(os.path.join(folder, module), encoding="utf-8") as f:
        src = re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M)
    src = re.sub(r"^export default class", "class", src, flags=re.M)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(STUB + MOD_STUB + src + "\nlet res;\n" + body + "\nconsole.log(JSON.stringify(res));\n")
        out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def t(addr, status=None, parent=None, created=0, state="live"):
    return {"address": addr, "status": status, "parent": parent, "created_ms": created, "state": state, "agent": "claude-code"}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Grid(unittest.TestCase):
    def pick(self, parent, terms):
        return run_js("grid.js", f"res = pick({json.dumps(parent)}, {json.dumps(terms)});")

    def test_urgency_and_grandchildren(self):
        terms = [t("a", "idle", "p", 1), t("b", "working", "p", 2), t("c", "done", "p", 3),
                 t("n", "blocked", "a", 4), t("z", "blocked", "other", 5), t("x", "done", "p", 6, state="exited")]
        r = self.pick("p", terms)
        self.assertEqual(r["grid"], ["n", "c", "b", "a"])         # blocked grandchild first; no strangers or exited
        self.assertEqual(r["depth"], {"a": 1, "b": 1, "c": 1, "n": 2})
        self.assertEqual((r["list"], r["gridWhat"], r["total"]), ([], "all", 4))

    def test_more_than_6_with_blocked(self):
        terms = [t(f"k{i}", "working", "p", i) for i in range(8)] + [t("b1", "blocked", "k1", 50), t("b2", "blocked", "p", 60)]
        r = self.pick("p", terms)
        self.assertEqual(r["grid"], ["b2", "b1"])                 # grid: blocked only
        self.assertEqual(r["gridWhat"], "blocked")
        self.assertEqual(len(r["list"]), 10)
        self.assertEqual(r["list"][:3], ["b2", "b1", "k7"])       # list: urgency, then the newest

    def test_more_than_6_without_blocked(self):
        terms = [t(f"k{i}", "idle", "p", i) for i in range(6)] + [t("d", "done", "p", 0), t("w", "working", "p", 0)]
        r = self.pick("p", terms)
        self.assertEqual(r["grid"], ["d", "w", "k5", "k4", "k3", "k2"])
        self.assertEqual(r["gridWhat"], "urgent")

    def test_no_children_all(self):
        r = self.pick("p", [t("a", "working"), t("b", "blocked"), {"address": "sh", "state": "live"}])
        self.assertEqual((r["children"], r["grid"]), (False, ["b", "a"]))

    def test_layout_with_list(self):
        terms = [t(f"k{i}", "working", "p", i) for i in range(7)]
        r = run_js("grid.js", f"res = buildLayout(pick('p', {json.dumps(terms)}));")
        body = r["children"][1]
        self.assertEqual(body["type"], "row")
        self.assertEqual(len(body["children"][1]["content"]["props"]["list"]), 7)
        self.assertEqual(body["children"][1]["content"]["mod"], "my-watch")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class BlockedWatch(unittest.TestCase):
    def rounds(self, steps):
        """steps: [(ms, [agents])] → each round's notice."""
        return run_js("blocked-watch.js", f"""
const st = newBatcher(); res = [];
for (const [now, list] of {json.dumps(steps)}) res.push(step(st, list, now).notice);""")

    def a(self, addr, status="blocked", focused=False):
        return {"address": addr, "status": status, "pane_name": addr.upper(), "focused": focused}

    def test_no_avalanche_at_start(self):
        r = self.rounds([(0, [self.a("x"), self.a("y")]), (9000, [self.a("x"), self.a("y")])])
        self.assertEqual(r, [None, None])

    def test_groups_in_5s(self):
        w = lambda k: self.a(k, "working")
        r = self.rounds([(0, [w("x"), w("y"), w("z")]), (1000, [self.a("x"), w("y"), w("z")]),
                         (3000, [self.a("x"), self.a("y"), self.a("z")]), (5500, [self.a("x"), self.a("y"), self.a("z")]),
                         (6000, [self.a("x"), self.a("y"), self.a("z")]), (9000, [self.a("x"), self.a("y"), self.a("z")])])
        self.assertEqual(r[:4], [None] * 4)                       # the batch started at 1000: not yet
        self.assertEqual(r[4]["title"], "3 agents need your approval")
        self.assertEqual(r[4]["action"], {"name": "my-tabs.watch-all"})
        self.assertIsNone(r[5])                                   # a single notice per batch

    def test_just_one_and_unblocked_leaves(self):
        w = lambda k: self.a(k, "working")
        r = self.rounds([(0, [w("x"), w("y")]), (1000, [self.a("x"), self.a("y")]),
                         (2000, [self.a("x"), w("y")]), (6000, [self.a("x"), w("y")])])
        self.assertEqual(r[3]["title"], "X needs your approval")
        self.assertEqual(r[3]["action"], {"name": "terminal.peek", "args": {"terminal": "x"}})

    def test_the_one_you_look_at_does_not_notify(self):
        r = self.rounds([(0, []), (1000, [self.a("x", focused=True)]), (7000, [self.a("x", focused=True)])])
        self.assertEqual(r, [None, None, None])

    # Children started with spawn-child have no pane: agents() misses them, terminals() has them.
    PANE = [{"address": "t1", "status": "working", "pane_name": None, "tab_name": "tb1a", "title": "claude",
             "focused": True}]

    def merged(self, terms, focus=None, pane=None):
        return run_js("blocked-watch.js", f"res = merge({json.dumps(self.PANE if pane is None else pane)}, "
                                          f"{json.dumps(terms)}, {json.dumps(focus)});")

    def child(self, addr, status="blocked", name=None, parent="t1", state="live"):
        return {"address": addr, "status": status, "name": name, "parent": parent, "state": state, "agent": "claude-code"}

    def test_merge_adds_paneless_children(self):
        terms = [{"address": "t1", "status": "working", "state": "live"}, self.child("t7", name="test-blocked3"),
                 {"address": "t9", "state": "live", "agent": "python3"},          # not an agent: no status
                 self.child("t8", state="finished"),
                 self.child("t5", parent=None),                                   # paneless top-level: not ours
                 self.child("vps/t3", parent="vps/t2"),                           # another machine's child
                 self.child("t4", status="error")]                                # error counts as blocked
        r = self.merged(terms)
        self.assertEqual([x["address"] for x in r], ["t1", "t7", "t4"])
        self.assertEqual(r[2]["status"], "blocked")
        self.assertEqual((r[0]["herdrRings"], r[1]["herdrRings"], r[1]["parent"]), (True, False, "t1"))
        self.assertEqual((r[1]["focused"], r[0]["focused"]), (False, True))

    def test_merge_focus_of_a_paneless_child(self):
        terms = [self.child("t7"), self.child("t8"), self.child("t6")]
        r = self.merged(terms, {"space": "s", "tab": "c", "pane": None, "terminal": "t7", "shown": None, "agent": "t8"})
        self.assertEqual([x["focused"] for x in r[1:]], [True, True, False])

    def test_merge_pane_agent_with_parent_is_ours(self):
        pane = [{"address": "t7", "status": "blocked", "pane_name": None, "tab_name": "tb9", "title": "", "focused": False}]
        r = self.merged([self.child("t7", name="kid")], pane=pane)
        self.assertEqual((r[0]["herdrRings"], run_js("blocked-watch.js", f"res = agentName({json.dumps(r[0])});")),
                         (False, "kid"))

    def test_child_blocked_notifies_and_counts(self):
        terms = lambda s: [{"address": "t1", "status": "working", "state": "live"}, self.child("t7", s, "test-blocked3")]
        steps = [(0, terms("working")), (1000, terms("blocked")), (6500, terms("blocked"))]
        r = run_js("blocked-watch.js", f"""
const st = newBatcher(); res = [];
for (const [now, terms] of {json.dumps(steps)}) res.push(step(st, merge({json.dumps(self.PANE)}, terms, null), now));""")
        self.assertEqual((r[1]["notice"], r[1]["blocked"], r[1]["working"]), (None, 1, 1))
        self.assertEqual(r[2]["notice"]["title"], "test-blocked3 needs your approval")
        self.assertEqual(r[2]["notice"]["action"], {"name": "terminal.peek", "args": {"terminal": "t7"}})

    def test_child_you_look_at_does_not_notify(self):
        steps = [(0, []), (1000, [self.child("t7")]), (7000, [self.child("t7")])]
        r = run_js("blocked-watch.js", f"""
const st = newBatcher(); res = [];
for (const [now, terms] of {json.dumps(steps)}) res.push(step(st, merge([], terms, {{terminal: "t7"}}), now).notice);""")
        self.assertEqual(r, [None, None, None])

    def test_top_level_with_pane_only_counted(self):
        # herdr rings and toasts for it already: ours only counts it in the title.
        pane = lambda s: [{"address": "t1", "status": s, "pane_name": "main", "focused": False}]
        tl = [{"address": "t1", "state": "live"}]
        steps = [(0, pane("working")), (1000, pane("blocked")), (7000, pane("blocked"))]
        r = run_js("blocked-watch.js", f"""
const st = newBatcher(); res = [];
for (const [now, p] of {json.dumps(steps)}) res.push(step(st, merge(p, {json.dumps(tl)}, null), now));""")
        self.assertEqual([x["notice"] for x in r], [None, None, None])
        self.assertEqual(r[2]["blocked"], 1)

    def test_my_try_fake_agent_only_counted(self):
        # `my-try agent blocked` (scripts/try.sh): a child with a pane, app my-try-fake; it shows in the user's window
        # too, which must not notify about it.
        pane = lambda s: [{"address": "t7", "status": s, "pane_name": None, "tab_name": "my-try agent", "focused": False,
                           "app": "my-try-fake"}]
        steps = [(0, pane("working")), (1000, pane("blocked")), (7000, pane("blocked"))]
        r = run_js("blocked-watch.js", f"""
const st = newBatcher(); res = [];
for (const [now, p] of {json.dumps(steps)}) res.push(step(st, merge(p, {json.dumps([self.child("t7")])}, null), now));""")
        self.assertEqual([x["notice"] for x in r], [None, None, None])
        self.assertEqual(r[2]["blocked"], 1)

    def test_paneless_fake_and_one_that_turns_fake_never_notify(self):
        # A paneless fake comes only from terminals() (its program in `agent`); a pending one whose report says
        # my-try-fake before the batch goes out leaves it.
        fake = {**self.child("t7"), "agent": "my-try-fake"}
        real, turned = self.child("t8"), {**self.child("t8"), "agent": "my-try-fake"}
        steps = [(0, []), (1000, [fake]), (7000, [fake]),
                 (8000, [real]), (9000, [turned]), (15000, [turned])]
        r = run_js("blocked-watch.js", f"""
const st = newBatcher(); res = [];
for (const [now, terms] of {json.dumps(steps)}) res.push(step(st, merge([], terms, null), now));""")
        self.assertEqual([x["notice"] for x in r], [None] * 6)
        self.assertEqual([x["blocked"] for x in r], [0, 1, 1, 1, 1, 1])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SnapshotVersion(unittest.TestCase):
    V4 = {"v": 4, "ctx_pct": 40, "model": "opus", "lim_5h_pct": 66, "lim_7d_pct": 72}

    def test_my_watch_ignores_other_versions(self):
        watch = os.path.join(REPO, "herdr", "mods", "my-watch")
        for v, expected in ((2, None), (3, None), (5, None), (None, None), (4, self.V4)):
            d = {**self.V4, "v": v} if v is not None else {k: x for k, x in self.V4.items() if k != "v"}
            self.assertEqual(run_js("main.js", f"res = snapshot({json.dumps(d)});", watch), expected, v)
        self.assertIsNone(run_js("main.js", "res = snapshot(null);", watch))

    def test_plan_ignores_other_versions(self):
        for v, expected in ((2, None), (3, None), (5, None), (4, self.V4)):
            self.assertEqual(run_js("plan.js", f"res = planSnapshot({json.dumps({**self.V4, 'v': v})});"), expected, v)
        no_limits = {"v": 4, "ctx_pct": 10}
        self.assertIsNone(run_js("plan.js", f"res = planSnapshot({json.dumps(no_limits)});"))

    def test_plan_latest_snapshot_of_each_account(self):
        lines = [json.dumps({**self.V4, "account": "second", "lim_5h_pct": 10}), "not json",
                 json.dumps({**self.V4, "account": "client-x"}), json.dumps({**self.V4, "account": "main", "lim_5h_pct": 20}),
                 json.dumps({**self.V4, "account": "second", "lim_5h_pct": 99}), json.dumps(self.V4),
                 # Left in the cache by the version before: never a third account.
                 json.dumps({**self.V4, "v": 3, "account": "work"}), json.dumps({**self.V4, "v": 3, "account": "personal"})]
        r = run_js("plan.js", f"res = latestByAccount({json.dumps(lines)}).map(d => [d.account, d.lim_5h_pct]);")
        self.assertEqual(r, [["main", 20], ["second", 10], ["client-x", 66]])
        # Only old snapshots (no account): still shown, without a label.
        r = run_js("plan.js", f"res = latestByAccount({json.dumps([json.dumps(self.V4)])}).map(d => d.account ?? null);")
        self.assertEqual(r, [None])

    def test_plan_accounts_with_both_windows(self):
        view = {"plan": [{**self.V4, "account": "main", "account_label": "office"},
                         {**self.V4, "account": "second", "lim_7d_pct": 3, "lim_5h_pct": None}]}
        r = run_js("plan.js", f"res = claudeAccounts({json.dumps(view)}).map(a => [a.provider, a.account, a.label, a.updated, a.meters.map(m => m.name + m.pct)]);")
        self.assertEqual(r, [["claude", "main", "office", self.V4.get("t"), ["5h66", "7d72"]],
                             ["claude", "second", "second", self.V4.get("t"), ["7d3"]]])
        self.assertEqual(run_js("plan.js", "res = claudeAccounts({plan: []});"), [])
        no_account = {"plan": [{k: x for k, x in self.V4.items() if k != "account"}]}   # old snapshot: the default profile
        self.assertEqual(run_js("plan.js", f"res = claudeAccounts({json.dumps(no_account)}).map(a => a.account);"), ["main"])

    def test_plan_accounts_labeled_with_a_second_profile(self):
        one = {"plan": [{**self.V4, "account": "main"}]}
        labeled = lambda view: run_js("plan.js", f"res = claudeAccounts({json.dumps(view)}).map(a => a.labeled);")
        self.assertEqual(labeled(one), [False])                               # single account: no name
        self.assertEqual(labeled({**one, "planTwoAccounts": True}), [True])   # second profile configured, no data yet

    def test_plan_read_says_when_there_is_a_second_profile(self):
        read = run_js("plan.js", "res = READ;")
        with tempfile.TemporaryDirectory() as d:
            env = home_env(d, {"PATH": os.environ["PATH"], "XDG_CONFIG_HOME": os.path.join(d, "c"), "XDG_CACHE_HOME": os.path.join(d, "k")})
            os.makedirs(os.path.join(d, "k", "my-herdr", "accounts"))
            with open(os.path.join(d, "k", "my-herdr", "accounts", "main.json"), "w") as f:
                f.write(json.dumps({**self.V4, "account": "main"}))
            log = os.path.join(d, "out.txt")

            def out():
                # Output to a file, not a pipe: on Windows a timeout kill leaves head/sed/tr holding a captured
                # pipe open, and communicate() then waits for them past the timeout.
                with open(log, "w+b") as f:
                    subprocess.run([*SH, "-c", read], env=env, stdin=subprocess.DEVNULL, stdout=f,
                                   stderr=subprocess.DEVNULL, timeout=30)
                with open(log, encoding="utf-8", errors="replace") as f:
                    return f.read().split("\n")
            self.assertEqual(out()[0][:1], "{")              # no config: only the snapshots
            conf = os.path.join(d, "c", "my-herdr", "second-profile")
            os.makedirs(os.path.dirname(conf))
            with open(conf, "w") as f:
                f.write("  \n")
            self.assertEqual(out()[0][:1], "{")              # empty: single account
            with open(conf, "w") as f:
                f.write("~/.claude-home\n")
            self.assertEqual(out()[:2][0], "#second-profile")
            self.assertEqual(json.loads(out()[1])["account"], "main")
            # The same rules as the Python readers (scripts/claude_account.py, claude/statusline.py).
            for text, two in (("\ufeff\"~/.claude-home\"  \r\n", True), ("/abs/p\n", True), ('""\n', False),
                              ("\ufeff\n", False), ("~/.claude\n", False), ("~/.claude/\n", False),
                              (d + "/.claude\n", False), ("\n~/.claude-home\n", False), ("rel/p\n", False)):
                with open(conf, "w", encoding="utf-8") as f:
                    f.write(text)
                self.assertEqual(out()[0] == "#second-profile", two, repr(text))


if __name__ == "__main__":
    unittest.main()

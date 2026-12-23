"""The Peers panel (herdr/mods/my-peers, group boxes and a conversation list): board.js
(groups, sessions in no group, conversations by state, the last sender, the ages, the live dot's colour) run in node
over peers.js, and its wiring (layout block, PANELS button, key, icon)."""
import json, os, re, shutil, subprocess, tempfile, unittest
from _platform import rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOD = os.path.join(REPO, "herdr", "mods", "my-peers")
NAME = "sesión-ñandú-pingüino-acción-ü"   # accents, 30 + a 2-digit index = 32 characters


def run_board(body, mods=("peers.js", "board.js")):
    """The mod's files (peers.js + board.js by default) without their imports, then body (JS that leaves the result
    in `res`)."""
    src = ""
    for m in mods:
        with open(os.path.join(MOD, m), encoding="utf-8") as f:
            src += re.sub(r'^import [\s\S]*? from "[^"]+";$', "", f.read(), flags=re.M) + "\n"
    d = tempfile.mkdtemp()
    try:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(src + "let res;\n" + body + "\nconsole.log(JSON.stringify(res));\n")
        out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    finally:
        rmtree(d)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def term(addr, name=None, status="idle", parent=None, labels=None):
    return {"address": addr, "state": "live", "status": status, "parent": parent,
            "labels": {**({"my.name": name} if name else {}), **(labels or {})}}


def orch(addr, name):
    return term(addr, name, labels={"my.orchestrator": "1"})


def link(a, b, state="active", n=1, last=100, keys=None):
    a, b = sorted([a, b])
    return {"a": a, "b": b, "state": state, "n": n, "last": last, "keys": keys or {}}


def groups(links, terms, machines=()):
    """groups() in one node run, in short: groups as [orchestrator, [members]], others as [address, role], and each
    conversation section as ["a b"]."""
    res = run_board(f"res = groups({json.dumps(links)}, new Map({json.dumps([[t['address'], t] for t in terms])}), "
                    f"{json.dumps(list(machines))});")
    res["g"] = [[g["orchestrator"], g["members"]] for g in res["groups"]]
    res["o"] = [[o["address"], o["role"]] for o in res["others"]]
    res["c"] = {k: [f"{c['a']} {c['b']}" for c in v] for k, v in res["conversations"].items()}
    return res


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Groups(unittest.TestCase):
    # Whole scenarios, seen from the laptop (this computer): O the orchestrator, S1 and S2 on
    # the desktop, P and Q on the laptop.
    O, S1, S2, P, Q = "desktop/t9", "desktop/t1", "desktop/t2", "t3", "t4"

    def terms(self):
        return [orch(self.O, "o"), term(self.S1, "s1"), term(self.S2, "s2"), term(self.P, "p"), term(self.Q, "q")]

    def assert_each_link_once(self, res, links):
        got = sorted(tuple(sorted([c["link"]["a"], c["link"]["b"]])) for v in res["conversations"].values() for c in v)
        self.assertEqual(got, sorted((l["a"], l["b"]) for l in links))

    def test_scenario_1_orchestrator_with_three_links(self):
        O, S1, S2, P = self.O, self.S1, self.S2, self.P
        links = [link(O, S1, last=98), link(O, S2, "resting", last=60), link(O, P, last=99)]
        res = groups(links, self.terms(), ["desktop"])
        self.assertEqual(res["g"], [[O, [P, S1, S2]]])          # members: this computer first, then by name
        self.assertEqual(res["o"], [])
        self.assertEqual(res["c"], {"live": [f"{O} {P}", f"{O} {S1}"], "quiet": [f"{O} {S2}"], "offline": []})
        self.assertEqual(res["alone"], [self.Q])

    def test_scenario_2_a_session_outside_the_group_is_not_in_a_group(self):
        O, S1, S2, P, Q = self.O, self.S1, self.S2, self.P, self.Q
        links = [link(O, S1), link(O, S2), link(O, P), link(Q, S1, "resting", last=50), link(Q, S2, "resting", last=40)]
        res = groups(links, self.terms(), ["desktop"])
        self.assertEqual(res["g"], [[O, [P, S1, S2]]])          # Q is no member
        self.assertEqual(res["o"], [[Q, ""]])                   # NOT IN A GROUP
        self.assert_each_link_once(res, links)
        self.assertEqual(res["c"]["quiet"], [f"{Q} {S1}", f"{Q} {S2}"])   # the end on this computer first
        self.assertEqual(res["alone"], [])

    def test_scenario_3_a_triangle_each_pair_its_own_row(self):
        O, S1, S2, P = self.O, self.S1, self.S2, self.P
        links = [link(O, S1), link(O, S2), link(O, P), link(P, S1, last=97)]
        res = groups(links, self.terms(), ["desktop"])
        self.assertEqual(res["g"], [[O, [P, S1, S2]]])          # P and S1 stay in the group
        self.assertEqual(res["o"], [])
        self.assert_each_link_once(res, links)
        self.assertIn(f"{P} {S1}", res["c"]["live"])

    def test_todays_single_link_with_the_last_sender(self):
        keys = {"t3": "my.peer.11111111.t9", self.O: "my.peer.eeeeeeee.t3"}
        terms = [orch(self.O, "o"), term(self.P, "p", labels={"my.peer.11111111.t9": "1.o.10.50.37.-.-"})]
        res = groups([link(self.O, self.P, n=37, keys=keys)], terms, ["desktop"])
        self.assertEqual(res["g"], [[self.O, [self.P]]])
        self.assertEqual(res["c"]["live"], [f"{self.O} {self.P}"])
        self.assertEqual(res["conversations"]["live"][0]["sender"], self.P)

    def test_no_orchestrator_one_box_of_sessions(self):
        res = groups([link("t1", "desktop/t2", "resting")], [term("t1", "z"), term("desktop/t2", "a")], ["desktop"])
        self.assertEqual(res["g"], [])
        self.assertEqual(res["o"], [["t1", ""], ["desktop/t2", ""]])   # by computer: this one first
        self.assertEqual(res["c"]["quiet"], ["t1 desktop/t2"])         # the end on this computer first

    def test_nine_sessions_three_computers_one_offline_and_a_child(self):
        """The report's case: preguntas on the desktop with api, docs, tests, win-check (here) and build (mini, offline);
        review-201 is preguntas's child; notes and scratch talk to each other here."""
        d = lambda t: f"desktop/{t}"
        terms = [orch(d("t1"), "preguntas"), term(d("t2"), "api"), term(d("t3"), "docs"), term(d("t4"), "tests"),
                 term(d("t5"), "review-201", parent=d("t1")), term("t5", "win-check"), term("t7", "scratch"),
                 term("t8", "notes"), term("mini/t4", "build"), term("t9", "idle-one"), term("t10", "idle-two")]
        links = [link(d("t1"), d("t2"), last=99), link(d("t1"), "t5", last=99), link(d("t5"), "t5", last=97),
                 link(d("t1"), d("t4"), last=94), link("t5", d("t3"), last=92), link(d("t1"), d("t3"), "resting", last=65),
                 link("t7", "t8", "resting", last=50), link(d("t1"), "mini/t4", "offline", last=0),
                 link(d("t1"), d("t5"), last=98)]
        res = groups(links, terms, ["desktop", "mini"])
        self.assertEqual(res["g"], [[d("t1"), ["t5", d("t2"), d("t3"), d("t4"), "mini/t4"]]])
        self.assertEqual(res["groups"][0]["children"], {d("t1"): [d("t5")]})   # preguntas's child is in its group
        self.assertEqual(res["o"], [["t8", ""], ["t7", ""]])
        self.assertEqual(res["c"]["live"], [f"{d('t1')} {d('t2')}", f"{d('t1')} t5", f"{d('t1')} {d('t5')}",
                                            f"t5 {d('t5')}", f"{d('t1')} {d('t4')}", f"t5 {d('t3')}"])
        self.assertEqual(res["c"]["quiet"], [f"{d('t1')} {d('t3')}", "t8 t7"])
        self.assertEqual(res["c"]["offline"], [f"{d('t1')} mini/t4"])
        self.assertEqual(res["alone"], ["t9", "t10"])

    def test_children_of_group_members_are_in_the_group_linked_or_not(self):
        """The orchestrator's and the members' live children (and grandchildren) are in the group, under their
        parent, whether they message anyone or only their parent; an exited child, or the child of a session in no
        group, is not."""
        terms = [orch("t1", "o"), term("t2", "m"), term("t3", "q"),
                 term("t4", "issue-b", parent="t1"), term("t5", "issue-a", parent="t1"),   # by name: a then b
                 term("t6", "review", parent="t2"), term("t7", "grandkid", parent="t5"),
                 {**term("t8", "gone", parent="t1"), "state": "exited"}, term("t9", "qkid", parent="t3"),
                 term("t10", "talker", parent="t1")]
        links = [link("t1", "t2"), link("t10", "t2"), link("t3", "t2", "resting"), link("t9", "t3")]
        res = groups(links, terms)
        self.assertEqual(res["g"], [["t1", ["t2"]]])
        self.assertEqual(res["groups"][0]["children"], {"t1": ["t5", "t4", "t10"], "t2": ["t6"], "t5": ["t7"]})
        self.assertEqual(res["o"], [["t3", ""], ["t9", "child of q"]])   # not in the group: t3 and its child
        self.assertNotIn("t10", [a for a, _ in res["o"]])                 # a child that messages others stays in

    def test_only_agent_sessions_or_linked_terminals_are_children(self):
        """A child with no agent status (a Codex notice terminal, a my-try window, an `hc run` build) is no session,
        unless it has a shown link."""
        terms = [orch("t1", "o"), term("t2", "m"), term("t4", "agent", parent="t1"),
                 term("t5", "build", status=None, parent="t1"), term("t6", "notice", status=None, parent="t2"),
                 term("t7", "linked", status=None, parent="t1")]
        res = groups([link("t1", "t2"), link("t7", "t2")], terms)
        self.assertEqual(res["groups"][0]["children"], {"t1": ["t4", "t7"]})

    def test_an_agent_behind_a_plain_terminal_shows_under_the_nearest_shown_ancestor(self):
        terms = [orch("t1", "o"), term("t3", "shell", status=None, parent="t1"),
                 term("t5", "deep", "working", parent="t3"), term("t6", "deeper", parent="t5"),
                 term("t2", "m"), term("t8", "box", status=None, parent="t2"), term("t9", "nested", parent="t8")]
        res = groups([link("t1", "t2")], terms)
        self.assertEqual(res["groups"][0]["children"], {"t1": ["t5"], "t5": ["t6"], "t2": ["t9"]})

    def test_an_orchestrator_with_no_links_has_its_box(self):
        res = groups([], [orch("t1", "o"), term("t2", "x")], [])
        self.assertEqual(res["g"], [["t1", []]])                # no members yet
        self.assertEqual(res["groups"][0]["children"], {})
        self.assertEqual(res["alone"], ["t2"])

    def test_two_orchestrators_linked_are_members_of_each_other(self):
        terms = [orch("t1", "a"), orch("desktop/t2", "b"), term("t3", "x")]
        res = groups([link("t1", "desktop/t2"), link("t3", "desktop/t2")], terms, ["desktop"])
        # this computer's group first; t3 is in b's group only.
        self.assertEqual(res["g"], [["t1", ["desktop/t2"]], ["desktop/t2", ["t1", "t3"]]])

    def test_not_linked_is_live_main_agents_without_a_link(self):
        terms = [term("t1", "a"), term("t2", "b"), term("t3", "kid", parent="t1"), term("t4", "shell", status=None),
                 {**term("t5", "gone"), "state": "exited"}, term("desktop/t6", "far"), term("t7", "h")]
        res = groups([link("t1", "t2"), link("t1", "t7", "hidden")], terms, ["desktop"])
        self.assertEqual(res["alone"], ["t7", "desktop/t6"])   # a hidden link does not count

    def test_ago_in_words(self):
        res = run_board("res = [agoWords(100, 100), agoWords(100, 109), agoWords(100, 159), agoWords(100, 225), "
                        "agoWords(100, 100 + 60 * 49), agoWords(105, 100)];")
        self.assertEqual(res, ["<1 min ago", "9 min ago", "59 min ago", "2 h ago", "2 d ago", "<1 min ago"])

    def test_explaining_tooltips_take_the_peers_json_thresholds(self):
        """explainTips(): the texts, with the minutes and hours from thresholds() (defaults: 10 min,
        2 h; peers.json can change them)."""
        res = run_board('res = [explainTips(null), explainTips(thresholds(null)), '
                        'explainTips(thresholds(\'{"active_minutes": 25, "resting_hours": 6}\'))];')
        self.assertEqual(res[0], res[1])
        self.assertEqual(res[0]["group"], "A coordinator is a session the user marked to hand out and merge work. "
                                          "Its group is every session that messages it directly.")
        self.assertEqual(res[0]["coordinator"], "Marked by the user. Hands out and merges the group's work; grants no permissions.")
        self.assertEqual(res[0]["member"], "Messages the coordinator directly.")
        self.assertEqual(res[0]["others"], "These sessions talk to others, but not directly to a coordinator.")
        self.assertEqual(res[0]["sessions"], "Sessions that message each other. None is marked as coordinator.")
        self.assertEqual(res[0]["live"], "A message in the last 10 min, or the other session is still working on the last one")
        self.assertEqual(res[0]["quiet"], "No message for 10 min or more. It disappears after 2 h.")
        self.assertEqual(res[2]["live"], "A message in the last 25 min, or the other session is still working on the last one")
        self.assertEqual(res[2]["quiet"], "No message for 25 min or more. It disappears after 6 h.")
        self.assertEqual(res[2]["group"], res[0]["group"])

    def test_a_yellow_accent_gives_way_to_the_orchestrators_gold(self):
        """activeInk(): with an accent unlike the gold, live dots use the accent; with a yellow accent close to ansi3,
        t.working, else ansi4."""
        themes = {"blue": {"accent": "#3b82f6", "ansi3": "#e5c07b", "working": "#22c55e", "ansi4": "#61afef"},
                  "yellow": {"accent": "#e8b84a", "ansi3": "#e5c07b", "working": "#22c55e", "ansi4": "#61afef"},
                  "yellow-no-working": {"accent": "#e5c07b", "ansi3": "#e5c07b", "ansi4": "#61afef"}}
        res = run_board(f"res = Object.fromEntries(Object.entries({json.dumps(themes)}).map(([k, t]) => [k, activeInk(t)]));")
        self.assertEqual(res, {"blue": "#3b82f6", "yellow": "#22c55e", "yellow-no-working": "#61afef"})

    def test_last_sender_from_the_two_sides_entries(self):
        """The newest entry wins; on a tie the one with d=o; d=o → its own end sent it, d=i → the far end did;
        entries that still disagree, an unreadable entry or none at all: null."""
        cases = [("1.o.10.50.3.-.-", "1.i.10.40.2.-.-", "t1"),             # t1's send is newest
                 ("1.i.10.40.3.-.-", "1.o.10.50.2.-.-", "desktop/t2"),
                 ("1.i.10.60.3.-.-", "1.o.10.50.2.-.-", "desktop/t2"),   # t1 received last
                 (None, "1.i.10.50.2.-.-", "t1"),                         # one side only
                 ("1.o.10.50.3.-.-", "1.i.10.50.2.-.-", "t1"),             # a tie that agrees
                 ("1.o.10.50.3.-.-", "1.o.10.50.2.-.-", None),             # a tie of two sends
                 ("1.i.10.50.3.-.-", "1.i.10.50.2.-.-", None),             # a tie of two receipts
                 ("2.o.10.50.3.-.-", None, None),                          # not a valid value
                 (None, None, None)]
        js = []
        for a_val, b_val, _ in cases:
            terms = [term("t1", labels={"my.peer.eeeeeeee.t2": a_val} if a_val else {}),
                     term("desktop/t2", labels={"my.peer.eeeeeeee.t1": b_val} if b_val else {})]
            keys = {**({"t1": "my.peer.eeeeeeee.t2"} if a_val else {}),
                    **({"desktop/t2": "my.peer.eeeeeeee.t1"} if b_val else {})}
            lk = {"a": "desktop/t2", "b": "t1", "keys": keys}
            js.append(f"lastSender({json.dumps(lk)}, new Map({json.dumps([[t['address'], t] for t in terms])}))")
        self.assertEqual(run_board(f"res = [{', '.join(js)}];"), [c[2] for c in cases])

    def test_twenty_sessions_three_machines_from_labels(self):
        """About 20 sessions with 32-character accented names over three machines, in pairs across machines (the
        canonical label format through peerLinks): each session once in SESSIONS, each link once and live, with its
        sender from the labels."""
        own = {"id": "eeeeeeee" + "0" * 24, "host": "laptop-host"}
        machines = [{"name": "desktop", "id": "11111111" + "0" * 24, "state": "connected"},
                    {"name": "servidor", "id": "11223344" + "0" * 24, "state": "connected"}]
        prefix = ["", "desktop/", "servidor/"]
        core = ["eeeeeeee", "11111111", "11223344"]
        terms = []
        for i in range(20):
            m, nxt = i % 3, (i + 1) % 3
            labels = {"my.name": f"{NAME}{i:02d}"}
            if i % 2 == 0 and i + 1 < 20:
                labels[f"my.peer.{core[nxt]}.t{i + 1}"] = "1.o.29000000.29000995.3.-.-"
            terms.append({"address": f"{prefix[m]}t{i}", "state": "live", "status": "idle", "labels": labels})
        self.assertEqual({len(t["labels"]["my.name"]) for t in terms}, {32})
        res = run_board(f"""
            const terms = {json.dumps(terms)};
            const ls = peerLinks(terms, {{ own: {json.dumps(own)}, machines: {json.dumps(machines)}, now: 29001000 }});
            const g = groups(ls, new Map(terms.map(t => [t.address, t])), ["servidor", "desktop"]);
            res = [g.groups.length, g.others.length, g.conversations.live.length, g.conversations.quiet.length,
              g.conversations.live.every(c => c.sender && Number(c.sender.split("/").pop().slice(1)) % 2 === 0),
              g.alone.length];""")
        self.assertEqual(res, [0, 20, 10, 0, True, 0])


class Wiring(unittest.TestCase):
    def read(self, *p):
        with open(os.path.join(REPO, *p), encoding="utf-8") as f:
            return f.read()

    def test_layout_button_key_and_icon(self):
        layout = json.loads(self.read("herdr", "layouts", "my.json"))

        def find(n, id_):
            if isinstance(n, dict):
                if n.get("id") == id_:
                    return n
                for c in n.get("children", []) + [v for k, v in n.items() if k != "children"]:
                    f = find(c, id_)
                    if f:
                        return f
            elif isinstance(n, list):
                for c in n:
                    f = find(c, id_)
                    if f:
                        return f
            return None
        body = find(layout, "panel-body")
        self.assertIn("peers", [c["id"] for c in body["children"]])
        self.assertEqual(find(body, "peers")["content"]["mod"], "my-peers")
        keys = json.loads(self.read("herdr", "config", "keys.json"))
        bound = [k for k, v in keys["layout:my"].items() if v == "my-tabs.peers"]
        self.assertEqual(len(bound), 1)
        self.assertEqual(sum(1 for sec in keys.values() for k in sec if k == bound[0]), 1, "the Peers key clashes")
        self.assertIn('{ id: "peers", label: "Peers", icon: "mods/my-peers/peers.svg" }', self.read("herdr", "mods", "my-tabs", "main.js"))
        self.assertTrue(os.path.isfile(os.path.join(MOD, "peers.svg")))


if __name__ == "__main__":
    unittest.main()

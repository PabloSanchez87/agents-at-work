"""herdr/mods/*/peers.js (peer links): the canonical cases (tests/fixtures/peer-links-cases.json), the same
answers as claude/hooks/peers.py (Python = JS, also on inputs the cases do not hold), its copies kept equal, and the
pieces only the mods have (addresses, Remove link, names)."""
import json, os, shutil, sys, unittest
from test_my_watch import run_js

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "claude", "hooks"))
import peers  # noqa: E402

CASES = os.path.join(REPO, "tests", "fixtures", "peer-links-cases.json")
COPIES = [os.path.join(REPO, "herdr", "mods", m, "peers.js") for m in ("my-agents", "my-spaces", "my-peers")]
FOLDER = os.path.dirname(COPIES[0])


def cases():
    with open(CASES, encoding="utf-8") as f:
        return json.load(f)


def link_inputs(c):
    """The fixture's link cases plus variants (other minutes and thresholds), for the Python = JS comparison."""
    out = []
    for x in c["links"]:
        for dn in (0, -5, 3, 9, 11, 125, 1500):
            for th in (x.get("thresholds"), {"active_minutes": 1, "resting_hours": 0.5, "purge_hours": 1}):
                out.append({"terminals": x["terminals"], "now": x["now"] + dn, "th": th or peers.DEFAULTS,
                            "cores": x.get("cores"), "hosts": x.get("hosts")})
    return out


def key_inputs(c):
    keys = [x["key"] for x in c["keys"]]
    return keys + [k.upper() for k in keys] + [k + "x" for k in keys] + [k.replace(".t", ".T") for k in keys] + [
        "my.peer.@-ps.t1", "my.peer.@ps-.t1", "my.peer.@p_s.t1", "my.peer.@.t1", "my.peer.t1", "my.peer.@ps.t",
        "my.peer.abcdef01.t1a", "my.peer.abcdef01.1t", "my.peer.@a.b.t9z", None, 5]


def value_inputs(c):
    vals = [x["value"] for x in c["values"]]
    return vals + [v + ".1" for v in vals] + [v.replace("o", "-") for v in vals] + [
        "1.o.1.1.1.-.-", "1.o.0.0.0.-.-", "1.o.1.1.1234567890123.-.-", "1.o.1.1.123456789012.-.-", "1.o.+1.1.1.-.-",
        "1.o. 1.1.1.-.-", "1.i.1.1.1.1.1", "1.o.1.1.1.-1.-", "1.o.1.1.01.-.-", None, 3]


def text_inputs(c):
    return [x["text"] for x in c["thresholds"]] + [
        "1e999", '{"active_minutes": 1e999}', '{"active_minutes": 5, "active_minutes": 0}', "﻿﻿{}",
        '{"purge_hours": 0.0001}', '{"resting_hours": -0.0}', '{"active_minutes": [1]}', '{"active_minutes": {}}',
        "  {\"active_minutes\": 3}  ", "null", "3"]


JS = """
  res = {
    keys: %(keys)s.map(parseKey),
    values: %(values)s.map(parseValue),
    thresholds: %(texts)s.map(thresholds),
    links: %(links)s.map(x => links(x.terminals, x.now, x.th, x.cores ?? {}, x.hosts ?? {})),
  };"""


def run_all(keys, values, texts, link_cases):
    return run_js("peers.js", JS % {"keys": json.dumps(keys), "values": json.dumps(values), "texts": json.dumps(texts),
                                     "links": json.dumps(link_cases)}, folder=FOLDER)


class Copies(unittest.TestCase):
    def test_copies_are_identical(self):
        texts = []
        for p in COPIES:
            with open(p, encoding="utf-8") as f:
                texts.append(f.read())
        for p, text in zip(COPIES[1:], texts[1:]):
            self.assertEqual(texts[0], text, f"{os.path.relpath(p, REPO)} must be a copy of herdr/mods/my-agents/peers.js")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Cases(unittest.TestCase):
    """peers.js against the canonical cases (one node process for all: on native Windows each process costs)."""

    @classmethod
    def setUpClass(cls):
        c = cls.c = cases()
        cls.res = run_all([x["key"] for x in c["keys"]], [x["value"] for x in c["values"]],
                          [x["text"] for x in c["thresholds"]],
                          [{"terminals": x["terminals"], "now": x["now"], "th": x.get("thresholds") or peers.DEFAULTS,
                            "cores": x.get("cores"), "hosts": x.get("hosts")} for x in c["links"]])

    def test_keys(self):
        for x, got in zip(self.c["keys"], self.res["keys"]):
            self.assertEqual(got, x["expect"], x["key"])

    def test_values(self):
        for x, got in zip(self.c["values"], self.res["values"]):
            self.assertEqual(got, x["expect"], x["value"])

    def test_thresholds(self):
        for x, got in zip(self.c["thresholds"], self.res["thresholds"]):
            self.assertEqual(got, x["expect"], x.get("why", x["text"]))

    def test_links(self):
        for x, got in zip(self.c["links"], self.res["links"]):
            self.assertEqual(got, x["expect"], x["why"])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class PythonEqualsJs(unittest.TestCase):
    """The same answers from claude/hooks/peers.py and peers.js, on the cases and on variants of them."""

    def test_same_answers(self):
        c = cases()
        keys, values, texts, link_cases = key_inputs(c), value_inputs(c), text_inputs(c), link_inputs(c)
        js = run_all(keys, values, texts, link_cases)
        py_key = lambda k: list(peers.parse_key(k)) if peers.parse_key(k) else None
        self.assertEqual(js["keys"], [py_key(k) for k in keys])
        self.assertEqual(js["values"], [peers.parse_value(v) for v in values])
        self.assertEqual(js["thresholds"], [peers.thresholds_from_text(t) for t in texts])
        py_links = [peers.links(x["terminals"], x["now"], x["th"], x["cores"], x["hosts"]) for x in link_cases]
        for i, (j, p) in enumerate(zip(js["links"], py_links)):
            self.assertEqual(j, p, (i, link_cases[i]["now"]))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Ui(unittest.TestCase):
    def test_remove_link_value_and_ago(self):
        # Own value: only the cut changes. No usable own value: the far end's, mirrored, without its turn.
        res = run_js("peers.js", """res = [
            [withCut("1.o.10.20.3.7.-", 25), withCut("1.i.10.20.3.-.15", 25), withCut(null, 25, "1.o.10.20.3.7.-"),
             withCut("broken", 25, "1.i.10.20.3.-.-"), withCut(null, 25, null), withCut(undefined, 25, "1.-.10.20.3.-.-")],
            [ago(100, 100), ago(100, 103), ago(100, 165), ago(100, 220), ago(100, 100 + 3 * 1440), ago(105, 100)]];""",
                     folder=FOLDER)
        self.assertEqual(res[0], ["1.o.10.20.3.7.25", "1.i.10.20.3.-.25", "1.i.10.20.3.-.25", "1.o.10.20.3.-.25", None, None])
        self.assertEqual(res[1], ["<1m", "3m", "1h 5m", "2h", "3d", "<1m"])
        # What Remove link writes is a value the readers accept.
        self.assertIsNotNone(peers.parse_value(res[0][2]))

    def test_addresses(self):
        # peerLinks: pairs() on terminals() as herdr gives them, back with addresses; an unknown core or a host
        # stays "<core8>/<t>" / "<host>/<t>", not openable; a host of a known machine reads as that machine.
        terms = [{"address": "t1", "state": "live", "status": "idle", "turn": 1, "labels": {
                    "my.peer.11111111.t5f": "1.o.29000000.29000995.2.-.-",
                    "my.peer.@ps.t6": "1.i.29000000.29000995.1.-.-",
                    "my.peer.@far-host.t3": "1.i.29000000.29000995.1.-.-",
                    "my.peer.12345678.t4": "1.i.29000000.29000995.1.-.-"}},
                 {"address": "desktop/t5f", "state": "live", "status": "idle", "turn": 1,
                  "labels": {"my.peer.eeeeeeee.t1": "1.i.29000000.29000997.3.-.-"}},
                 {"address": "desktop/t6", "state": "live", "status": "idle", "turn": 1, "labels": {}},
                 {"address": "t9", "state": "finished", "labels": {"my.peer.eeeeeeee.t1": "1.o.29000000.29000995.1.-.-"}}]
        ctx = {"own": OWN, "machines": MACHINES, "now": NOW}
        res = run_js("peers.js", f"res = peerLinks({json.dumps(terms)}, {json.dumps(ctx)});", folder=FOLDER)
        self.assertEqual([(x["a"], x["b"], x["state"], x["openable"]) for x in res], [
            ("12345678/t4", "t1", "active", False), ("desktop/t5f", "t1", "active", True),
            ("desktop/t6", "t1", "active", True), ("far-host/t3", "t1", "active", False)])
        both = res[1]
        self.assertEqual((both["since"], both["last"], both["n"]), (29000000, 29000997, 3))
        self.assertEqual(both["keys"], {"t1": "my.peer.11111111.t5f", "desktop/t5f": "my.peer.eeeeeeee.t1"})
        # No core id yet: nothing (no "<core8>/<t>" flash).
        self.assertEqual(run_js("peers.js", f"res = peerLinks({json.dumps(terms)}, {{ own: null, machines: [], now: {NOW} }});",
                                folder=FOLDER), [])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Names(unittest.TestCase):
    """sessionName is a twin of my-tabs/names.js resolveName (same cases); peerName adds the machine."""

    def test_session_name_twin_and_peer_name(self):
        with open(os.path.join(REPO, "tests", "fixtures", "session-names.json"), encoding="utf-8") as f:
            v = json.load(f)
        terms = [{"address": "t1", "labels": {"my.name": "preguntas"}},
                 {"address": "desktop/t5f", "labels": {"my.name": "acción-ñandú"}}]
        res = run_js("peers.js", f"""
            const map = new Map({json.dumps(terms)}.map(x => [x.address, x]));
            res = [{json.dumps([x['t'] for x in v])}.map(sessionName),
                   ["t1", "desktop/t5f", "far-host/t3"].map(a => peerName(a, map)), clock(29001000)];""", folder=FOLDER)
        self.assertEqual(res[0], [x["name"] for x in v])
        self.assertEqual(res[1], ["preguntas", "acción-ñandú · desktop", "far-host/t3"])
        self.assertRegex(res[2], r"^\d\d:\d\d$")


OWN = {"id":"eeeeeeee000000000000000000000000", "host": "lapt"}
MACHINES = [{"name": "desktop", "id": "11111111000000000000000000000000", "host": "ps", "state": "connected"}]
NOW = 29001000


def term(address, labels, status="idle"):
    return {"address": address, "state": "live", "status": status, "turn": 1, "labels": labels}


@unittest.skipUnless(shutil.which("node"), "node not installed")
class RemoveLink(unittest.TestCase):
    """The label Remove link writes: always on a terminal of this computer (a bare address)."""

    def remove(self, terms, address):
        ctx = {"own": OWN, "machines": MACHINES}
        return run_js("peers.js", f"""
            const terms = {json.dumps(terms)}, ctx = {json.dumps(ctx)};
            const map = new Map(terms.map(x => [x.address, x]));
            const ls = peerLinks(terms, {{ ...ctx, now: {NOW} }});
            res = linksOf(ls, {json.dumps(address)}).map(l => removeLinkLabel(l, {json.dumps(address)}, map, ctx, {NOW}));""",
                      folder=FOLDER)

    def test_cuts_the_local_rows_own_entry(self):
        terms = [term("t1", {"my.peer.11111111.t5f": "1.o.29000000.29000990.4.7.-"}),
                 term("desktop/t5f", {"my.peer.eeeeeeee.t1": "1.i.29000000.29000990.4.-.-"})]
        self.assertEqual(self.remove(terms, "t1"), [{"terminal": "t1", "peerKey": "my.peer.11111111.t5f", "value": "1.o.29000000.29000990.4.7.29001000"}])
        # From the remote row the local end is still the one written.
        self.assertEqual(self.remove(terms, "desktop/t5f"), [{"terminal": "t1", "peerKey": "my.peer.11111111.t5f", "value": "1.o.29000000.29000990.4.7.29001000"}])

    def test_no_local_entry_mirrors_the_far_side(self):
        terms = [term("t1", {}), term("desktop/t5f", {"my.peer.eeeeeeee.t1": "1.o.29000000.29000990.4.9.-"})]
        self.assertEqual(self.remove(terms, "desktop/t5f"), [{"terminal": "t1", "peerKey": "my.peer.11111111.t5f", "value": "1.i.29000000.29000990.4.-.29001000"}])

    def test_local_pair_uses_own_core(self):
        terms = [term("t1", {}), term("t2", {"my.peer.eeeeeeee.t1": "1.o.29000000.29000990.2.-.-"})]
        self.assertEqual(self.remove(terms, "t1"), [{"terminal": "t2", "peerKey": "my.peer.eeeeeeee.t1", "value": "1.o.29000000.29000990.2.-.29001000"}])

    def test_never_another_machines_terminal(self):
        machines = MACHINES + [{"name": "vps", "id": "aaaabbbb000000000000000000000000", "host": "vps", "state": "connected"}]
        terms = [term("desktop/t5f", {"my.peer.aaaabbbb.t2": "1.o.29000000.29000990.2.-.-"}), term("vps/t2", {})]
        ctx = {"own": OWN, "machines": machines}
        res = run_js("peers.js", f"""
            const terms = {json.dumps(terms)}, ctx = {json.dumps(ctx)};
            const ls = peerLinks(terms, {{ ...ctx, now: {NOW} }});
            res = [ls.length, linksOf(ls, "desktop/t5f").map(l => removeLinkLabel(l, "desktop/t5f", new Map(terms.map(x => [x.address, x])), ctx, {NOW}))];""",
                     folder=FOLDER)
        self.assertEqual(res, [1, [None]])

    def test_one_way_link_cuts_the_local_owner(self):
        terms = [term("t1", {"my.peer.@far-host.t3": "1.i.29000000.29000990.1.-.-"})]
        self.assertEqual(self.remove(terms, "t1"), [{"terminal": "t1", "peerKey": "my.peer.@far-host.t3", "value": "1.i.29000000.29000990.1.-.29001000"}])


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TwentyRows(unittest.TestCase):
    """About 20 sessions with 32-character accented names, half on another machine, each linked to the next."""

    def test_links_of_every_row(self):
        name = "sesión-ñandú-pingüino-acción-ü"   # accents, 30 + the index = 32 characters
        terms = []
        for i in range(20):
            addr = f"t{i}" if i % 2 == 0 else f"desktop/t{i}"
            nxt = f"t{(i + 1) % 20}"
            core = "11111111" if (i + 1) % 2 else "eeeeeeee"
            terms.append(term(addr, {"my.name": f"{name}{i:02d}", f"my.peer.{core}.{nxt}": "1.o.29000000.29000995.3.-.-"}))
        self.assertEqual({len(t["labels"]["my.name"]) for t in terms}, {32})
        res = run_js("peers.js", f"""
            const terms = {json.dumps(terms)};
            const ls = peerLinks(terms, {{ own: {json.dumps(OWN)}, machines: {json.dumps(MACHINES)}, now: {NOW} }});
            res = [ls.length, terms.map(t => linksOf(ls, t.address).map(l => l.peer).sort())];""", folder=FOLDER)
        self.assertEqual(res[0], 20)
        addr = [t["address"] for t in terms]
        self.assertEqual(res[1], [sorted([addr[i - 1], addr[(i + 1) % 20]]) for i in range(20)])


if __name__ == "__main__":
    unittest.main()

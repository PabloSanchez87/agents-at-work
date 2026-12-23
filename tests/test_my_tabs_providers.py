"""Provider boxes for the bottom bar (herdr/mods/my-tabs/providers.js, codex.js, agy.js and the box adapters in
plan.js, resources.js and grant.js). Run with node, stripping the imports; without node, skipped. Fake folders live
under a temporary home: never the real accounts."""
import calendar, json, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest import mock
from _home import home_env
from _platform import SH, executable

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABS = os.path.join(REPO, "herdr", "mods", "my-tabs")
STUB = "const exec = async () => ({}), appWindow = () => ({});\n"


sys.path.insert(0, os.path.join(REPO, "scripts"))
import preferences  # noqa: E402


def labels(home, prefs):
    """The labels file as preferences.py writes it, in that home."""
    with mock.patch.dict(os.environ, home_env(home), clear=True):
        preferences.write_labels(prefs, before=False)


def source(name):
    with open(os.path.join(TABS, name), encoding="utf-8") as f:
        return re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M)


def run_js(body, name="providers.js", stub=STUB):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(stub + source(name) + "\nlet res;\n" + body + "\nconsole.log(JSON.stringify(res ?? null));\n")
        out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def script(name, const):
    """The sh script a module exports (const name), as text."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(STUB + source(name) + f"\nprocess.stdout.write({const});\n")
        return subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=True).stdout


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Providers(unittest.TestCase):
    NOW = 1_780_000_000

    def acc(self, account, pct5=10, pct7=20, updated=None, group=None, provider="codex"):
        return {"provider": provider, "account": account, "plan": "Team", "updated": updated or self.NOW - 60,
                "meters": [{"group": group, "name": "5h", "pct": pct5, "resets": self.NOW + 600},
                           {"group": group, "name": "7d", "pct": pct7, "resets": self.NOW + 6000}]}

    def box(self, provider, accounts):
        return run_js(f"res = providerBox('{provider}', {json.dumps(accounts)}, {self.NOW});")

    def test_single_account_has_no_label(self):
        b = self.box("codex", [self.acc("main")])
        self.assertEqual([c["label"] for c in b["columns"]], [None])
        self.assertEqual([r["txt"] for r in b["columns"][0]["rows"]], ["5h", "7d"])
        self.assertEqual((b["title"], b["icon"]), ("Codex", "icons/codex.svg"))

    def test_two_accounts_labeled_default_first(self):
        for provider in ("claude", "codex", "agy"):
            b = self.box(provider, [self.acc("home"), dict(self.acc("main"), label="office")])
            self.assertEqual([c["label"] for c in b["columns"]], ["office", "home"], provider)
            self.assertIn("account office", b["columns"][0]["tooltip"])

    def test_never_more_than_two_rows(self):
        a = self.acc("main", provider="agy", group="Gemini")
        a["meters"] += [dict(m, group="Claude") for m in a["meters"]]
        b = self.box("agy", [a])
        self.assertTrue(all(len(c["rows"]) <= 2 for c in b["columns"]))
        # Only the first group (Gemini) is drawn, unlabeled; the Claude/GPT group goes to the tooltip.
        self.assertEqual([c["label"] for c in b["columns"]], [None])
        self.assertEqual([r["txt"] for r in b["columns"][0]["rows"]], ["5h", "7d"])
        self.assertIn("Claude 5h 10% 7d 20%", b["columns"][0]["tooltip"])
        two = self.box("agy", [a, dict(a, account="team")])
        self.assertEqual([c["label"] for c in two["columns"]], ["main", "team"])

    def test_labeled_flag_names_a_single_account(self):
        a = dict(self.acc("main", provider="claude"), labeled=True)
        self.assertEqual([c["label"] for c in self.box("claude", [a])["columns"]], ["main"])

    def test_stale_and_reset(self):
        a = self.acc("main", updated=self.NOW - 7200)
        a["meters"][0]["resets"] = self.NOW - 1
        c = self.box("codex", [a])["columns"][0]
        self.assertTrue(c["stale"])
        self.assertEqual(c["rows"][0]["pct"], 0)
        self.assertEqual(c["rows"][1]["pct"], 20)
        self.assertIn("2 h", c["tooltip"])
        self.assertIn("plan Team", c["tooltip"])
        self.assertFalse(self.box("codex", [self.acc("main")])["columns"][0]["stale"])

    def test_tooltip_resets_with_day_and_not_past(self):
        a = self.acc("main")
        a["meters"][1]["resets"] = self.NOW + 3 * 86400   # weekly: another day
        tip = self.box("codex", [a])["columns"][0]["tooltip"]
        day = run_js(f"res = resetText({self.NOW + 3 * 86400}, {self.NOW});")
        self.assertIn(f"7d resets {day}", tip)
        self.assertRegex(day, r"\D+.* \d\d:\d\d$")                # a day before the time
        self.assertRegex(run_js(f"res = resetText({self.NOW + 60}, {self.NOW});"), r"^\d\d:\d\d$")
        a["meters"][0]["resets"] = self.NOW - 1                  # passed: no reset time
        self.assertNotIn("5h resets", self.box("codex", [a])["columns"][0]["tooltip"])

    def test_no_accounts_no_box_and_order(self):
        self.assertIsNone(self.box("agy", []))
        ids = run_js(f"res = buildBoxes({{ system: {{id:'system',kind:'system',title:null,icon:null,columns:[]}}, claude: [], "
                     f"codex: [{json.dumps(self.acc('main'))}], agy: [], grant: {{id:'grant',kind:'grant',title:null,icon:null,columns:[]}} }}, "
                     f"{self.NOW}).map(b => b.id);")
        self.assertEqual(ids, ["grant", "system", "codex"])
        self.assertEqual(run_js(f"res = buildBoxes({{ system: null, claude: [], codex: [], agy: [], grant: null }}, {self.NOW});"), [])


LINE = json.dumps({"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
    "limit_id": "codex", "primary": {"used_percent": 12.0, "window_minutes": 300, "resets_at": 1780000600},
    "secondary": {"used_percent": 3.5, "window_minutes": 10080, "resets_at": 1780600000}, "plan_type": "team"}}})


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Codex(unittest.TestCase):
    def parse(self, text):
        return run_js(f"res = parseCodex({json.dumps(text)});", "codex.js")

    def test_parse_two_accounts(self):
        r = self.parse(f"#account main\twork\n{LINE}\n#mtime 1779999000\n#account my team\n{LINE}\n#mtime 1779990000\n")
        self.assertEqual(r[0], {"provider": "codex", "account": "main", "label": "work", "plan": "Team", "updated": 1779999000,
                                "meters": [{"group": None, "name": "5h", "pct": 12, "resets": 1780000600},
                                           {"group": None, "name": "7d", "pct": 3.5, "resets": 1780600000}], "labeled": True})
        self.assertEqual([(a["account"], a["label"]) for a in r], [("main", "work"), ("my team", "my team")])

    def test_junk_line_omits_the_account_and_plan_beside(self):
        beside = json.dumps({"payload": {"plan_type": "plus", "rate_limits": {"primary": {"used_percent": 1, "resets_at": 5}}}})
        r = self.parse(f"#account main\twork\nnot json\n#mtime 1\n#account personal\n{beside}\n#mtime 2\n")
        self.assertEqual([(a["account"], a["plan"], len(a["meters"])) for a in r], [("personal", "Plus", 1)])

    @unittest.skipUnless(shutil.which("sh"), "sh is not installed")
    def test_read_script_finds_accounts_never_auth(self):
        sh = script("codex.js", "READ_CODEX")
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            for folder, sub in ((".codex", "sessions/2026/12/05"), (".codex-personal", "sessions")):
                d = os.path.join(home, folder, sub)
                os.makedirs(d)
                with open(os.path.join(d, "a.jsonl"), "w", encoding="utf-8") as f:
                    f.write('{"type":"session_meta"}\n' + LINE + "\n")
                with open(os.path.join(home, folder, "auth.json"), "w", encoding="utf-8") as f:
                    f.write('{"secret":"TOKEN-NEVER-PRINTED"}')
            os.makedirs(os.path.join(home, ".codex-empty", "sessions"))   # no session file: an account without data
            cwd = os.path.join(tmp, "cwd")   # a trap in the current folder: never read when find gives nothing
            os.makedirs(cwd)
            with open(os.path.join(cwd, "trap.json"), "w", encoding="utf-8") as f:
                f.write('{"rate_limits": {"primary": {"used_percent": 1}}, "secret": "TRAP-NEVER-PRINTED"}\n')
            out = subprocess.run([*SH, "-c", sh], capture_output=True, text=True, encoding="utf-8", errors="replace", env=home_env(home), cwd=cwd, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertNotIn("TOKEN-NEVER-PRINTED", out.stdout)
            self.assertNotIn("TRAP-NEVER-PRINTED", out.stdout)
            self.assertIn("#account empty\n", out.stdout)
            r = self.parse(out.stdout)
            self.assertEqual([(a["account"], a["label"]) for a in r], [("main", "main"), ("personal", "personal")])   # no labels file
            labels(home, {"account.codex": "team-a"})
            out = subprocess.run([*SH, "-c", sh], capture_output=True, text=True, encoding="utf-8", errors="replace", env=home_env(home), cwd=cwd, timeout=120)
            self.assertEqual([a["label"] for a in self.parse(out.stdout)], ["team-a", "personal"])
            self.assertTrue(all(isinstance(a["updated"], int) and a["updated"] > 0 for a in r))
            self.assertTrue(all(a["labeled"] for a in r))   # three folders: labeled, though one has no data

    @unittest.skipUnless(shutil.which("sh"), "sh is not installed")
    def test_newest_session_without_limits_falls_back_to_the_previous(self):
        sh = script("codex.js", "READ_CODEX")
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            d = os.path.join(home, ".codex", "sessions")
            os.makedirs(d)
            old, new = os.path.join(d, "a.jsonl"), os.path.join(d, "b.jsonl")
            with open(old, "w", encoding="utf-8") as f:
                f.write(LINE + "\n")
            with open(new, "w", encoding="utf-8") as f:
                f.write('{"type":"session_meta"}\n')   # just opened: no limits yet
            os.utime(old, (1_700_000_000, 1_700_000_000))
            out = subprocess.run([*SH, "-c", sh], capture_output=True, text=True, encoding="utf-8", errors="replace", env=home_env(home), timeout=120)
            r = self.parse(out.stdout)
            self.assertEqual([(a["account"], a["updated"], a["labeled"]) for a in r], [("main", 1_700_000_000, False)])


AGY = ("Gemini Models\tWeekly Limit Remaining\t100%\t2026-12-12T11:31:12Z\n"
       "Gemini Models\tFive Hour Limit Remaining\t75%\t2026-12-05T16:31:12Z\n"
       "Claude and GPT models\tWeekly Limit Remaining\t100%\t1970-01-01T00:00:00Z\n"
       "Claude and GPT models\tFive Hour Limit Remaining\t90%\t1970-01-01T00:00:00Z\n")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Agy(unittest.TestCase):
    NOW = 1_780_000_000

    def parse(self, text):
        return run_js(f"res = parseAgy({json.dumps(text)}, {self.NOW});", "agy.js")

    def test_parse_used_percent_5h_first(self):
        r = self.parse("#account main\tpersonal\n" + AGY)
        self.assertEqual(len(r), 1)
        a = r[0]
        self.assertEqual((a["provider"], a["account"], a["label"], a["updated"]), ("agy", "main", "personal", self.NOW))
        self.assertEqual([(m["group"], m["name"], m["pct"]) for m in a["meters"]],
                         [("Gemini", "5h", 25), ("Gemini", "7d", 0), ("Claude", "5h", 10), ("Claude", "7d", 0)])
        self.assertEqual(a["meters"][0]["resets"], calendar.timegm((2026, 12, 5, 16, 31, 12)))
        self.assertIsNone(a["meters"][2]["resets"])               # epoch 0 = unknown

    def test_no_usable_line_and_partial(self):
        r = self.parse("#account main\nPlease sign in first\n#account work\nGemini Models\tWeekly Limit Remaining\t40%\t2026-12-12T11:31:12Z\nnoise\n")
        self.assertEqual([(a["account"], a["labeled"], [(m["group"], m["name"], m["pct"]) for m in a["meters"]]) for a in r],
                         [("main", True, []), ("work", True, [("Gemini", "7d", 60)])])
        self.assertFalse(self.parse("#account main\tpersonal\n" + AGY)[0]["labeled"])

    def test_failed_round_keeps_the_last_data(self):
        prev = self.parse("#account main\tpersonal\n" + AGY)
        prev[0]["updated"] = self.NOW - 4000
        r = run_js(f"res = mergeAgy({json.dumps(prev)}, parseAgy('#account main\\thome\\n#account team\\n', {self.NOW}));", "agy.js")
        self.assertEqual([(a["account"], a["label"], a["updated"], len(a["meters"]), a["labeled"]) for a in r], [("main", "home", self.NOW - 4000, 4, True)])
        fresh = run_js(f"res = mergeAgy({json.dumps(prev)}, parseAgy({json.dumps('#account main' + chr(10) + AGY)}, {self.NOW}));", "agy.js")
        self.assertEqual(fresh[0]["updated"], self.NOW)

    @unittest.skipUnless(shutil.which("sh"), "sh is not installed")
    def test_read_script_accounts_and_no_binary(self):
        sh = script("agy.js", "READ_AGY")
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            env = home_env(home)
            env["PATH"] = "/usr/bin:/bin"
            env.pop("USERPROFILE", None)
            env.pop("LOCALAPPDATA", None)   # a real Windows install must not leak in
            run = lambda: subprocess.run([*SH, "-c", sh], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120)
            self.assertEqual((run().returncode, run().stdout), (0, ""))   # no agy: nothing
            b = os.path.join(home, ".local", "bin")
            os.makedirs(b)
            executable(os.path.join(b, "agy"),   # fake agy: prints its HOME's name
                       '#!/bin/sh\n[ "$1" = usage ] && printf "Gemini Models\\tWeekly Limit Remaining\\t50%%\\t%s\\n" "$(basename "$HOME")/$(basename "${USERPROFILE:-none}")"\n')
            os.makedirs(os.path.join(home, ".agy-team"))
            labels(home, {"account.agy": "home"})
            out = run().stdout
            self.assertEqual(out, "#account main\thome\nGemini Models\tWeekly Limit Remaining\t50%\thome/none\n"
                                  "#account team\nGemini Models\tWeekly Limit Remaining\t50%\t.agy-team/.agy-team\n")

    @unittest.skipUnless(shutil.which("sh"), "sh is not installed")
    def test_read_script_finds_windows_install(self):
        # Not on PATH nor in ~/.local/bin: the Windows installer's folder, %LOCALAPPDATA%\agy\bin\agy.exe.
        sh = script("agy.js", "READ_AGY")
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            os.makedirs(home)
            env = home_env(home)
            env["PATH"] = "/usr/bin:/bin"
            env.pop("USERPROFILE", None)
            env["LOCALAPPDATA"] = os.path.join(tmp, "local")
            b = os.path.join(tmp, "local", "agy", "bin")
            os.makedirs(b)
            executable(os.path.join(b, "agy.exe"),
                       '#!/bin/sh\n[ "$1" = usage ] && printf "Gemini Models\\tWeekly Limit Remaining\\t40%%\\n"\n')
            out = subprocess.run([*SH, "-c", sh], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120).stdout
            self.assertEqual(out, "#account main\tmain\nGemini Models\tWeekly Limit Remaining\t40%\n")


if __name__ == "__main__":
    unittest.main()

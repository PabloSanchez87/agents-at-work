"""session-link.js (herdr/mods/my-tabs): the tab name and the lead agent's own session name follow each other."""
import json, os, re, shutil, subprocess, tempfile, time, unittest
from _platform import rmtree

MODS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "herdr", "mods", "my-tabs")


def run_js(body):
    """Loads names.js and session-link.js without their imports and runs body (JS that leaves the result in `res`)."""
    src = ""
    for name in ("names.js", "session-link.js"):
        with open(os.path.join(MODS, name), encoding="utf-8") as f:
            src += re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M) + "\n"
    d = tempfile.mkdtemp()
    try:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(src + "\nlet res;\n" + body + "\nconsole.log(JSON.stringify(res ?? null));\n")
        out = subprocess.run(["node", p], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=30)
    finally:
        rmtree(d)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def obs(agent="claude-code", tab_name="foo", name=None, status="idle", addr="t1", tab="tb1"):
    return {"addr": addr, "agent": agent, "tab": tab, "tabName": tab_name, "name": name, "status": status}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Observe(unittest.TestCase):
    def test_names_from_titles(self):
        spaces = [{"machine": None, "tabs": [{"id": "a", "name": " foo ", "named": True}, {"id": "b", "name": "2", "named": False},
                                             {"id": "c", "name": "x", "named": True}, {"id": "d", "name": "y", "named": True}]},
                  {"machine": "laptop", "tabs": [{"id": "r", "name": "z", "named": True}]}]
        panes = [{"tab": "a", "terminal": "t1", "app": "claude-code", "program": {"agent": True}},
                 {"tab": "b", "terminal": "t2", "app": "codex", "program": {"agent": True}},
                 {"tab": "c", "terminal": "t3", "app": "antigravity", "program": {"agent": True}},
                 {"tab": "d", "terminal": "t4", "app": "pi", "program": {"agent": True}},
                 {"tab": "r", "terminal": "laptop/t1", "app": "claude-code", "program": {"agent": True}}]
        terms = [{"address": "t1", "title": "✳ probe-x", "status": "idle"},
                 {"address": "t2", "title": "⠧ probe | my-herdr-170", "status": "working"},
                 {"address": "t3", "title": "", "status": "idle"},
                 {"address": "t4", "title": "pi", "status": "idle"},
                 {"address": "laptop/t1", "title": "x", "status": "idle"}]
        res = run_js(f"res = observe({json.dumps(spaces)}, {json.dumps(panes)}, {json.dumps(terms)});")
        self.assertEqual(res, [
            {"addr": "t1", "agent": "claude-code", "tab": "a", "tabName": "foo", "name": "probe-x", "status": "idle"},
            {"addr": "t2", "agent": "codex", "tab": "b", "tabName": None, "name": "probe", "status": "working"},
            {"addr": "t3", "agent": "antigravity", "tab": "c", "tabName": "x", "name": None, "status": "idle"},
        ])

    def test_codex_unnamed_title_is_no_name(self):
        res = run_js('res = [AGENTS.codex.nameOf("my-herdr-170"), AGENTS.codex.nameOf("a | b | proj"), AGENTS["claude-code"].nameOf("")];')
        self.assertEqual(res, [None, "a | b", None])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Prompt(unittest.TestCase):
    """promptEmpty: only an input line that is empty or shows a known placeholder."""
    RULE = "─" * 20

    def empty(self, agent, lines):
        return run_js(f"res = promptEmpty({json.dumps(agent)}, {json.dumps(lines)});")

    def test_claude(self):
        past = ["❯ say only: ok", "", "● ok", ""]
        self.assertTrue(self.empty("claude-code", past + [self.RULE, "❯", self.RULE, "  personal · Haiku", "  ⏵⏵ auto mode on"]))
        self.assertTrue(self.empty("claude-code", [self.RULE, '❯ Try "write a test for link.js"', self.RULE]))
        self.assertFalse(self.empty("claude-code", past + [self.RULE, "❯ half typed", self.RULE]))
        self.assertFalse(self.empty("claude-code", [self.RULE, "❯", "  second line of a draft", self.RULE]))
        self.assertTrue(self.empty("claude-code", ["╭────╮", "│ ❯  │", "╰────╯"]))
        self.assertFalse(self.empty("claude-code", ["no prompt here"]))
        self.assertFalse(self.empty("claude-code", None))

    def test_codex_and_agy(self):
        self.assertTrue(self.empty("codex", ["› Reply ok", "• ok", "", "› Ask Codex to do anything", "", "  GPT · ~/x"]))
        self.assertTrue(self.empty("codex", ["› Ask a follow-up question"]))
        self.assertFalse(self.empty("codex", ["› fix the bug"]))
        self.assertTrue(self.empty("antigravity", [self.RULE, "> Auto mode: edits & safe commands auto-approved (shift+tab to cycle)", self.RULE]))
        self.assertTrue(self.empty("antigravity", ["> /rename", "  ⎿  Conversation renamed to: x", self.RULE, ">", self.RULE]))
        self.assertFalse(self.empty("antigravity", [self.RULE, "> hello", self.RULE]))
        self.assertFalse(self.empty("unknown-agent", [">"]))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Step(unittest.TestCase):
    """step and its callbacks: what to type, what to copy, and no loops."""

    def run_steps(self, js):
        return run_js("const st = newLink(); const out = [];\n"
                      "const s = (seen, now) => { const r = step(st, seen, now); out.push(r); return r; };\n"
                      + js + "\nres = out;")

    def test_baseline_does_nothing(self):
        # A mismatch that existed before the window started is left alone.
        res = self.run_steps(f"s([{json.dumps(obs(tab_name='foo', name='bar'))}], 0); s([{json.dumps(obs(tab_name='foo', name='bar'))}], 1000);")
        self.assertEqual(res, [[], []])

    def test_f2_types_rename_once_until_it_shows(self):
        a, b = obs(tab_name="old", name="old"), obs(tab_name="new", name="old")
        done = obs(tab_name="new", name="new")
        res = self.run_steps(f"s([{json.dumps(a)}], 0);\n"
                             f"const r = s([{json.dumps(b)}], 1000);\n"
                             "typing(st, 't1');\n"
                             f"s([{json.dumps(b)}], 2000);\n"                    # in flight: not again
                             "out.push(typed(st, 't1', 'ok', 2500, 'new'));\n"
                             f"s([{json.dumps(b)}], 3000);\n"                    # typed, waiting for the title
                             f"s([{json.dumps(done)}], 4000); s([{json.dumps(done)}], 5000);")
        self.assertEqual(res, [[], [{"kind": "type", "addr": "t1", "agent": "claude-code", "text": "/rename new", "name": "new"}],
                               [], None, [], [], []])

    def test_busy_agent_is_not_typed_into(self):
        a, b, idle = obs(tab_name="old", name="old"), obs(tab_name="new", name="old", status="working"), obs(tab_name="new", name="old")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000); s([{json.dumps(b)}], 2000);\n"
                             f"s([{json.dumps(obs(tab_name='new', name='old', status='done'))}], 3000);\n"
                             f"s([{json.dumps(idle)}], 4000);")
        self.assertEqual([len(x) for x in res], [0, 0, 0, 0, 1])
        self.assertEqual(res[4][0]["kind"], "type")

    def test_no_type_when_names_match_or_cleared(self):
        a = obs(tab_name="old", name="x")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(obs(tab_name='x', name='x'))}], 1000);\n"
                             f"s([{json.dumps(obs(tab_name=None, name='x'))}], 2000);")
        self.assertEqual(res, [[], [], []])

    def test_status_mismatch_retries_failure_gives_up(self):
        a, b = obs(tab_name="old", name="old"), obs(tab_name="new", name="old")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000); typing(st, 't1');\n"
                             "out.push(typed(st, 't1', 'later', 1500, 'new'));\n"
                             f"s([{json.dumps(b)}], 2000); typing(st, 't1');\n"     # asked again
                             "out.push(typed(st, 't1', 'failed', 2500, 'new'));\n"
                             f"s([{json.dumps(b)}], 3000); s([{json.dumps(b)}], 9000);")
        self.assertEqual([x if not isinstance(x, list) else len(x) for x in res],
                         [0, 1, None, 1, 'typing the rename failed ("new")', 0, 0])

    def test_typed_but_never_shows_is_warned_once(self):
        a, b = obs(tab_name="old", name="old"), obs(tab_name="new", name="old")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000); typing(st, 't1'); typed(st, 't1', 'ok', 1000, 'new');\n"
                             f"s([{json.dumps(b)}], 5000); s([{json.dumps(b)}], 11000); s([{json.dumps(b)}], 20000);")
        self.assertEqual([len(x) for x in res], [0, 1, 0, 1, 0])
        self.assertEqual(res[3][0]["kind"], "warn")

    def test_agent_rename_claude_checks_then_renames_tab_without_echo(self):
        a, b = obs(tab_name="foo", name="foo"), obs(tab_name="foo", name="bar")
        echoed = obs(tab_name="bar", name="bar")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000);\n"
                             f"s([{json.dumps(b)}], 1500);\n"                     # check in flight: not asked twice
                             "out.push(checked(st, 't1', 'bar', 'bar', 'tb1', 1500));\n"
                             f"s([{json.dumps(b)}], 2000);\n"                     # tab rename not seen yet
                             f"s([{json.dumps(echoed)}], 3000); s([{json.dumps(echoed)}], 4000);")
        self.assertEqual(res, [[], [{"kind": "check", "addr": "t1", "tab": "tb1", "name": "bar"}], [],
                               {"kind": "tab", "addr": "t1", "tab": "tb1", "name": "bar"}, [], [], []])

    def test_generated_title_is_not_copied(self):
        # Claude's AI title is not its custom-title: the check says no (a few tries, the record may lag), the tab
        # keeps the user's name.
        a, b = obs(tab_name="foo", name="Claude Code"), obs(tab_name="foo", name="Fix the login bug")
        js = f"s([{json.dumps(a)}], 0);\n"
        for i in range(1, 8):
            js += f"s([{json.dumps(b)}], {i * 1000}); out.push(checked(st, 't1', 'Fix the login bug', null, 'tb1', {i * 1000 + 100}));\n"
        res = self.run_steps(js)
        kinds = [[x["kind"] for x in r] for r in res if isinstance(r, list)]
        self.assertEqual(kinds, [[]] + [["check"]] * 5 + [[], []])   # CHECKS tries, then it stops
        self.assertEqual([r for r in res if not isinstance(r, list)], [None] * 7)

    def test_stale_check_is_dropped(self):
        a, b, c = obs(tab_name="foo", name="foo"), obs(tab_name="foo", name="bar"), obs(tab_name="foo", name="baz")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000); s([{json.dumps(c)}], 1500);\n"
                             "out.push(checked(st, 't1', 'bar', 'bar', 'tb1', 1600));")
        self.assertIsNone(res[3])

    def test_codex_copies_only_from_a_synced_name(self):
        synced, renamed = obs("codex", "foo", "foo"), obs("codex", "foo", "bar")
        auto0, auto1 = obs("codex", "foo", None), obs("codex", "foo", "Reply with ok")
        res = self.run_steps(f"s([{json.dumps(synced)}], 0); s([{json.dumps(renamed)}], 1000);\n"
                             f"s([{json.dumps(obs('codex', 'bar', 'bar'))}], 2000);")
        self.assertEqual(res, [[], [{"kind": "tab", "addr": "t1", "tab": "tb1", "name": "bar"}], []])
        res = self.run_steps(f"s([{json.dumps(auto0)}], 0); s([{json.dumps(auto1)}], 1000);")
        self.assertEqual(res, [[], []])   # Codex named an unnamed thread by itself: not the user's

    def test_agy_typed_once_never_copied(self):
        a, b = obs("antigravity", "old", None), obs("antigravity", "new", None)
        res = self.run_steps(f"s([{json.dumps(a)}], 0); const r = s([{json.dumps(b)}], 1000); typing(st, 't1'); typed(st, 't1', 'ok', 1100, 'new');\n"
                             f"s([{json.dumps(b)}], 2000); s([{json.dumps(b)}], 30000);")
        self.assertEqual([len(x) for x in res], [0, 1, 0, 0])

    def test_unsafe_name_is_never_typed(self):
        a, b = obs(tab_name="old", name="old"), obs(tab_name="bad‮name", name="old")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000);")
        self.assertEqual(res, [[], []])

    def test_long_agent_name_is_not_typed_back(self):
        # A Claude name longer than the tab keeps (NAME_MAX) is copied cut, and the cut tab is in sync.
        long = "investigate the login bug in the session linker"
        a, b = obs(tab_name="foo", name="foo"), obs(tab_name="foo", name=long)
        cut = long[:32]
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000);\n"
                             f"out.push(checked(st, 't1', {json.dumps(long)}, {json.dumps(long)}, 'tb1', 1100));\n"
                             f"s([{json.dumps(obs(tab_name=cut, name=long))}], 2000); s([{json.dumps(obs(tab_name=cut, name=long))}], 3000);")
        self.assertEqual(res[2], {"kind": "tab", "addr": "t1", "tab": "tb1", "name": cut})
        self.assertEqual(res[3:], [[], []])

    def test_second_f2_while_typing_types_the_new_name(self):
        # The tab changed while the first rename was in flight: the new name is typed next.
        a = obs(tab_name="old", name="old")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(obs(tab_name='fooo', name='old'))}], 1000); typing(st, 't1');\n"
                             f"s([{json.dumps(obs(tab_name='foo', name='old'))}], 2000);\n"
                             "out.push(typed(st, 't1', 'ok', 2500, 'fooo'));\n"
                             f"s([{json.dumps(obs(tab_name='foo', name='fooo'))}], 3000);")
        self.assertEqual(res[1][0]["name"], "fooo")
        self.assertEqual(res[2], [])
        self.assertIsNone(res[3])
        self.assertEqual(res[4], [{"kind": "type", "addr": "t1", "agent": "claude-code", "text": "/rename foo", "name": "foo"}])

    def test_names_with_leading_symbols(self):
        # Titles drop leading symbols ("#12 fix" shows as "12 fix").
        a, b = obs(tab_name="old", name="old"), obs(tab_name="#12 fix", name="old")
        shown = obs(tab_name="#12 fix", name="12 fix")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000); typing(st, 't1'); typed(st, 't1', 'ok', 1100, '#12 fix');\n"
                             f"s([{json.dumps(shown)}], 2000); s([{json.dumps(shown)}], 20000);")
        self.assertEqual(res[1][0]["text"], "/rename #12 fix")
        self.assertEqual(res[2:], [[], []])   # in sync: no false warning
        a, b = obs(tab_name="foo", name="foo"), obs(tab_name="foo", name="12 fix")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000);\n"
                             "out.push(checked(st, 't1', '12 fix', '#12 fix', 'tb1', 1100));")
        self.assertEqual(res[2], {"kind": "tab", "addr": "t1", "tab": "tb1", "name": "#12 fix"})

    def test_moved_to_another_tab_is_a_baseline(self):
        # The same terminal now leads another, named tab: nothing is typed.
        res = self.run_steps(f"s([{json.dumps(obs(tab_name='foo', name='foo'))}], 0);\n"
                             f"s([{json.dumps(obs(tab_name='other', name='foo', tab='tb2'))}], 1000);\n"
                             f"s([{json.dumps(obs(tab_name='other', name='foo', tab='tb2'))}], 2000);")
        self.assertEqual(res, [[], [], []])

    def test_first_name_after_a_blank_title_is_a_baseline(self):
        # A resumed session shows its old name after a blank title: the user's tab name stays.
        res = self.run_steps(f"s([{json.dumps(obs(tab_name='foo', name=None))}], 0);\n"
                             f"s([{json.dumps(obs(tab_name='foo', name='bar'))}], 1000); s([{json.dumps(obs(tab_name='foo', name='bar'))}], 2000);\n"
                             f"s([{json.dumps(obs('codex', 'foo', None, addr='t2'))}], 0); s([{json.dumps(obs('codex', 'foo', 'bar', addr='t2'))}], 1000);")
        self.assertEqual(res, [[], [], [], [], []])

    def test_newer_agent_rename_wins_over_an_owed_f2(self):
        # F2 "foo" while the agent works; the user then renames inside the agent to "bar".
        base = obs(tab_name="old", name="old")
        res = self.run_steps(f"s([{json.dumps(base)}], 0); s([{json.dumps(obs(tab_name='foo', name='old', status='working'))}], 1000);\n"
                             f"s([{json.dumps(obs(tab_name='foo', name='bar', status='working'))}], 2000);\n"
                             "out.push(checked(st, 't1', 'bar', 'bar', 'tb1', 2100));\n"
                             f"s([{json.dumps(obs(tab_name='foo', name='bar'))}], 3000); s([{json.dumps(obs(tab_name='bar', name='bar'))}], 4000);")
        self.assertEqual(res[2], [{"kind": "check", "addr": "t1", "tab": "tb1", "name": "bar"}])
        self.assertEqual(res[3], {"kind": "tab", "addr": "t1", "tab": "tb1", "name": "bar"})
        self.assertEqual(res[4:], [[], []])   # "foo" is never typed
        # Codex: from a name that was in sync before the F2.
        res = self.run_steps(f"s([{json.dumps(obs('codex', 'old', 'old'))}], 0); s([{json.dumps(obs('codex', 'foo', 'old', 'working'))}], 1000);\n"
                             f"s([{json.dumps(obs('codex', 'foo', 'bar', 'working'))}], 2000); s([{json.dumps(obs('codex', 'foo', 'bar'))}], 3000);")
        self.assertEqual(res[2], [{"kind": "tab", "addr": "t1", "tab": "tb1", "name": "bar"}])
        self.assertEqual(res[3], [])

    def test_generated_title_does_not_cancel_an_owed_f2(self):
        # An AI title that changes during the turn is not the user's: the F2 is still typed.
        res = self.run_steps(f"s([{json.dumps(obs(tab_name='old', name='Claude Code'))}], 0);\n"
                             f"s([{json.dumps(obs(tab_name='foo', name='Claude Code', status='working'))}], 1000);\n"
                             f"s([{json.dumps(obs(tab_name='foo', name='Sleep command', status='working'))}], 2000);\n"
                             "out.push(checked(st, 't1', 'Sleep command', null, 'tb1', 2100));\n"
                             + "".join(f"s([{json.dumps(obs(tab_name='foo', name='Sleep command'))}], {t}); out.push(checked(st, 't1', 'Sleep command', null, 'tb1', {t + 100}));\n"
                                       for t in range(3000, 9000, 1000)))
        self.assertIsNone(res[3])
        steps = [r for r in res[4:] if isinstance(r, list)]
        # While the transcript checks are owed (CHECKS, the record may lag) nothing is typed; then the F2 is.
        self.assertEqual([[x["kind"] for x in r] for r in steps], [["check"]] * 4 + [["type"], ["type"]])
        self.assertEqual(steps[4][0]["text"], "/rename foo")

    def test_check_retries_until_the_record_shows(self):
        # The custom-title record (or the session id) can lag the title by a pass or two.
        a, b = obs(tab_name="foo", name="foo"), obs(tab_name="foo", name="bar")
        res = self.run_steps(f"s([{json.dumps(a)}], 0); s([{json.dumps(b)}], 1000);\n"
                             "out.push(checked(st, 't1', 'bar', 'foo', 'tb1', 1100));\n"
                             f"s([{json.dumps(b)}], 2000);\n"
                             "out.push(checked(st, 't1', 'bar', 'bar', 'tb1', 2100));")
        self.assertEqual(res[2], None)
        self.assertEqual(res[3], [{"kind": "check", "addr": "t1", "tab": "tb1", "name": "bar"}])
        self.assertEqual(res[4], {"kind": "tab", "addr": "t1", "tab": "tb1", "name": "bar"})

    def test_echo_expires(self):
        # Our tab rename never showed; a later F2 to that same name is the user's.
        res = self.run_steps(f"s([{json.dumps(obs('codex', 'foo', 'foo'))}], 0); s([{json.dumps(obs('codex', 'foo', 'bar'))}], 1000);\n"
                             f"s([{json.dumps(obs('codex', 'foo', 'qux'))}], 2000); s([{json.dumps(obs('codex', 'bar', 'qux'))}], 8000);")
        self.assertEqual(res[1][0]["kind"], "tab")
        self.assertEqual(res[3], [{"kind": "type", "addr": "t1", "agent": "codex", "text": "/rename bar", "name": "bar"}])

    def test_waiting_for_an_empty_prompt_is_told_once(self):
        # An idle agent whose prompt keeps text (a draft, or Claude's suggestion) is never typed into;
        # the user is told once that the rename waits.
        a, b = obs(tab_name="old", name="old"), obs(tab_name="new", name="old")
        js = f"s([{json.dumps(a)}], 0);\n" + "".join(f"s([{json.dumps(b)}], {t});\n" for t in (1000, 2000, 21000, 22000, 60000))
        res = self.run_steps(js)
        waits = [[x for x in r if x["kind"] == "wait"] for r in res]
        self.assertEqual([len(w) for w in waits], [0, 0, 0, 1, 0, 0])
        self.assertEqual(waits[3][0]["name"], "new")
        self.assertTrue(all(any(x["kind"] == "type" for x in r) for r in res[1:]))   # still a candidate each pass

    def test_typable_and_user_name(self):
        # A trailing backslash would turn Enter into a new line; names are cut by code points.
        res = run_js('res = [typable("ok"), typable("a\\\\"), typable(""), userName(" a\\nb "), '
                     '[...userName("x".repeat(31) + "😀😀")].length, userName("x".repeat(31) + "😀😀").endsWith("😀")];')
        self.assertEqual(res, [True, False, False, "a", 32, True])

    def test_custom_title_parsing(self):
        res = run_js('res = [customTitle(\'{"type":"custom-title","customTitle":"probe-c","sessionId":"x"}\\n\'), customTitle(""), '
                     'customTitle(\'{"type":"ai-title","aiTitle":"x"}\')];')
        self.assertEqual(res, ["probe-c", None, None])


@unittest.skipUnless(shutil.which("node") and shutil.which("sh"), "node or sh is not installed")
class ReadCustomTitle(unittest.TestCase):
    """READ_CUSTOM_TITLE against a fake cache and transcript in a temp home."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.home)

    def read(self, terminal="t1"):
        from _home import home_env
        from _platform import SH
        script = run_js("res = READ_CUSTOM_TITLE;")
        env = home_env(self.home)
        env.pop("CLAUDE_CONFIG_DIR", None)
        env.pop("XDG_CACHE_HOME", None)
        return subprocess.run([*SH, "-c", script, "cc", terminal], capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL,
                              env=env, timeout=30)

    def test_last_custom_title(self):
        os.makedirs(os.path.join(self.home, ".cache", "my-herdr", "cc"))
        with open(os.path.join(self.home, ".cache", "my-herdr", "cc", "t1.json"), "w", encoding="utf-8") as f:
            json.dump({"v": 3, "session_id": "abc-123"}, f)
        proj = os.path.join(self.home, ".claude-personal", "projects", "-x")
        os.makedirs(proj)
        with open(os.path.join(proj, "abc-123.jsonl"), "w", encoding="utf-8") as f:
            f.write('{"type":"custom-title","customTitle":"one","sessionId":"abc-123"}\n'
                    '{"type":"ai-title","aiTitle":"Something","sessionId":"abc-123"}\n'
                    '{"type":"custom-title","customTitle":"two","sessionId":"abc-123"}\n'
                    '{"type":"user","message":"hi"}\n')
        r = self.read()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["customTitle"], "two")

    def test_no_snapshot(self):
        self.assertEqual(self.read().returncode, 3)


@unittest.skipUnless(shutil.which("node") and shutil.which("sh"), "node or sh is not installed")
class Send(unittest.TestCase):
    """SEND against a fake hc in a temp home: a plain paste, killed if the core holds it (a draft)."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.home)

    def send(self, hc_body, hold):
        from _home import home_env
        from _platform import SH, executable
        bin_dir = os.path.join(self.home, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        executable(os.path.join(bin_dir, "hc"), "#!/bin/sh\n" + hc_body)
        env = home_env(self.home)
        env["HC_TERMINAL_ID"] = "t99"
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
        t0 = time.monotonic()
        r = subprocess.run([*SH, "-c", run_js("res = SEND;"), "sh", "t7", "/rename a b", str(hold)], capture_output=True, text=True,
                           encoding="utf-8", env=env, stdin=subprocess.DEVNULL, timeout=30)
        return r, time.monotonic() - t0

    def test_send_is_a_plain_paste(self):
        # SEND drops HC_TERMINAL_ID (else the core wraps the text as a message from another session) and keeps
        # Git Bash from turning "/rename x" into a Windows path. Its killer does not keep it waiting.
        r, took = self.send('printf "%s|" "$@"; echo "id=${HC_TERMINAL_ID-unset} conv=$MSYS_NO_PATHCONV"\n', 20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "send|--if|idle|t7|/rename a b|id=unset conv=1")
        self.assertLess(took, 10)

    def test_held_send_is_killed(self):
        # The core holds a send while a person has a draft, and pastes it into the draft after 60 s: SEND kills
        # hc send after $3 seconds (which cancels it), and sendResult reads that as "later".
        r, took = self.send("exec sleep 25\n", 1)
        self.assertGreater(r.returncode, 128)
        self.assertLess(took, 15)
        res = run_js(f"res = [sendResult({{code: {r.returncode}, stdout: '', stderr: ''}}), sendResult({{code: 0, stdout: '', stderr: ''}}), "
                     "sendResult({code: 10, stdout: '{\"error\":{\"kind\":\"status_mismatch\"}}', stderr: ''}), "
                     "sendResult({code: 1, stdout: 'not_found', stderr: ''})];")
        self.assertEqual(res, ["later", "ok", "later", "failed"])


if __name__ == "__main__":
    unittest.main()

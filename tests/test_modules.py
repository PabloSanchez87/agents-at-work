"""scripts/modules.py and scripts/modules.tsv: which module owns each thing the installers put in place."""
import contextlib, io, json, os, shutil, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "scripts")]
import _home  # noqa: F401  (no test writes the real home)
import modules
import preferences

ALL_ON = {m: True for m in modules.NAMES}
GUARDS = {"secrets_guard.py", "publish_gate.py", "remote_gate.py", "shared_checkout.py"}


class Manifest(unittest.TestCase):
    """The real file."""
    def names(self, kind, on, windows=False):
        return {r.name for r in modules.here(modules.load(), windows) if r.kind == kind and all(on[m] for m in r.modules)}

    def test_agrees_with_the_repo(self):
        self.assertEqual(modules.problems(), [])

    def test_guards_belong_to_guards_alone(self):
        owners = {r.name: r.modules for r in modules.load() if r.kind == "hook" and r.name in GUARDS or r.kind == "deny"}
        self.assertEqual(owners, {n: ("guards",) for n in GUARDS | {"*"}})

    def test_a_new_person_gets_the_guards_and_not_the_modules_that_are_off(self):
        on = preferences.modules({}, before=False)
        self.assertLessEqual(GUARDS, self.names("hook", on))
        self.assertNotIn("peer_links.py", self.names("hook", on))
        self.assertNotIn("my-retro", self.names("command", on))
        self.assertIn("fric", self.names("command", on))                 # `fric --mode` is how the notes are turned on
        self.assertIn("my-fric", self.names("mod", on))
        self.assertNotIn("codex:my-tests", self.names("skill", on))      # needs codex too
        self.assertIn("my-tests", self.names("skill", on))

    def test_everything_on_is_everything(self):
        self.assertEqual(self.names("hook", ALL_ON), {n for k, n in modules.installed_things() if k == "hook"})
        self.assertIn("codex:my-tests", self.names("skill", ALL_ON))

    def test_platform_matches_the_list_of_commands(self):
        with open(os.path.join(modules.REPO, "herdr", "mods", "my-commands", "commands.json"), encoding="utf-8") as f:
            posix = {c["name"] for c in json.load(f)["commands"] if c.get("posix_only")}
        self.assertEqual(self.names("command", ALL_ON) - self.names("command", ALL_ON, windows=True), posix)


class Disagreement(unittest.TestCase):
    """A small repo with one thing of each kind."""
    ROWS = ["core\tcommand\tone\tscripts/one.sh\t-", "core\tmod\tm\therdr/mods/m\t-", "guards\tdeny\t*\tclaude/settings.my-herdr.json\t-",
            "guards\thook\tg.py\tclaude/hooks/g.py\t-", "tests\tskill\ts\tclaude/skills/s\t-", "core\ttext\t10-core.md\tclaude/global/10-core.md\t-"]

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, True)
        for path, text in {
            "scripts/one.sh": "", "herdr/mods/m/mod.json": "", "claude/hooks/g.py": "", "claude/skills/s/SKILL.md": "",
            "claude/global/10-core.md": "", "herdr/mods/my-commands/commands.json": json.dumps({"commands": [{"name": "one"}]}),
            "claude/settings.my-herdr.json": json.dumps({"permissions": {"deny": ["x"]}, "hooks": {"PreToolUse": [
                {"hooks": [{"command": 'python3 -I "{{REPO}}/claude/hooks/g.py"'}]}]}}),
        }.items():
            self.put(path, text)

    def put(self, path, text):
        path = os.path.join(self.repo, *path.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def problems(self, rows):
        self.put("scripts/modules.tsv", "# comment\n\n" + "\n".join(rows) + "\n")
        return modules.problems(self.repo)

    def test_complete(self):
        self.assertEqual(self.problems(self.ROWS), [])
        self.assertEqual(self.problems([r + "\r" for r in self.ROWS]), [])      # saved with Windows line ends

    def test_each_missing_line_is_named(self):
        for row in self.ROWS:
            kind, name = row.split("\t")[1:3]
            self.assertEqual(self.problems([r for r in self.ROWS if r != row]), [f"{kind} {name}: no line in scripts/modules.tsv"])

    def test_repeated_unknown_and_missing_source(self):
        self.assertEqual(self.problems([*self.ROWS, self.ROWS[3]]), ["hook g.py: 2 lines"])
        self.assertEqual(self.problems([*self.ROWS, "core\thook\tgone.py\tclaude/hooks/gone.py\t-"]),
                         ["hook gone.py: listed, but the repo does not have it", "hook gone.py: claude/hooks/gone.py does not exist"])

    def test_a_line_that_cannot_be_read_stops_everything(self):
        for row, why in (("core\thook\tg.py", "not five fields"), ("core\t\thook\tg.py\tx", "not five fields"),
                         ("guard\thook\tg.py\tclaude/hooks/g.py\t-", "unknown module guard"),
                         ("core\thooks\tg.py\tclaude/hooks/g.py\t-", "unknown kind hooks"),
                         ("core\thook\tg.py\tclaude/hooks/g.py\twin", "unknown platform win")):
            got = self.problems([*self.ROWS, row])
            self.assertEqual(len(got), 1, got)
            self.assertIn(why, got[0])


class States(unittest.TestCase):
    """on, off (the person wrote it: remove) and - (not chosen: neither installed nor removed)."""
    def test_only_a_literal_off_is_off(self):
        got = modules.chosen({"module.parallel": "off", "module.codex": "on"}, before=False)
        self.assertEqual({m: got[m] for m in ("core", "guards", "parallel", "codex", "machines", "feedback")},
                         {"core": "on", "guards": "on", "parallel": "off", "codex": "on", "machines": "-", "feedback": "-"})
        self.assertEqual(modules.chosen({"feedback.mode": "off"}, before=True)["feedback"], "off")
        self.assertEqual(set(modules.chosen({}, before=True).values()), {"on"})

    def test_a_row_of_two_modules(self):
        row = modules.Row(("codex", "tests"), "skill", "x", "x", "")
        for codex, tests, want in (("on", "on", "on"), ("on", "-", "-"), ("off", "-", "off"), ("on", "off", "off")):
            self.assertEqual(modules.state(row, {"codex": codex, "tests": tests}), want)


class Installed(unittest.TestCase):
    """~/.config/my-herdr/modules and the rows the installers read."""
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        for p in (mock.patch.dict(os.environ, _home.home_env(self.home), clear=True),
                  mock.patch.object(preferences, "from_before", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def rows(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = modules.main(["rows"])
        return code, {tuple(x.split("\t")[:2]): x.split("\t")[3] for x in out.getvalue().splitlines()}, err.getvalue()

    def test_one_line_per_module(self):
        modules.write_installed({**{m: "on" for m in modules.NAMES}, "codex": "-", "tests": "off"})
        with open(os.path.join(self.home, ".config", "my-herdr", "modules"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.splitlines(), [f"{m}={'off' if m in ('codex', 'tests') else 'on'}" for m in modules.NAMES])
        self.assertEqual(modules.installed(), {m: m not in ("codex", "tests") for m in modules.NAMES})

    def test_rows_need_the_settings_program_first(self):
        code, rows, err = self.rows()
        self.assertEqual((code, rows), (1, {}))
        self.assertIn("claude-settings.py", err)

    def test_rows_follow_what_was_installed(self):
        preferences.save({"module.guards": "off", "module.tests": "off"})
        # The guards were asked off and nobody confirmed it: installed, so their commands stay.
        modules.write_installed({**modules.chosen(preferences.load()), "guards": "on"})
        code, rows, err = self.rows()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(rows["command", "my-env"], "on")
        self.assertEqual(rows["skill", "my-tests"], "off")
        self.assertEqual(rows["command", "my-claude"], "-")
        self.assertEqual(rows["skill", "herdr"], "on")


class GuardsOff(unittest.TestCase):
    """Whether the guards were turned off by a person: the state of the profiles, never a mark."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.a, self.b = (os.path.join(self.tmp, x) for x in "ab")

    def put(self, folder, *scripts):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": f'python3 -I "/x/claude/hooks/{s}"'}
                                                     for s in scripts]}]}}, f)

    def test_ours_installed_and_no_guard_anywhere(self):
        self.assertFalse(modules.guards_off([self.a, self.b]))      # nothing installed: nobody confirmed anything
        self.put(self.a, "herdr_context.py")
        self.assertTrue(modules.guards_off([self.a, self.b]))
        self.put(self.b, "remote_gate.py")                          # one of the four is enough
        self.assertFalse(modules.guards_off([self.a, self.b]))
        self.put(self.b, "guardian_secretos.py")                    # and so is a name from before
        self.assertFalse(modules.guards_off([self.a, self.b]))
        self.put(self.b, "of_mine.py")
        self.assertTrue(modules.guards_off([self.a, self.b]))

    def test_what_cannot_be_read_is_never_off(self):
        self.put(self.a, "herdr_context.py")
        os.makedirs(self.b)
        with open(os.path.join(self.b, "settings.json"), "w", encoding="utf-8") as f:
            f.write("{ not json")
        self.assertFalse(modules.guards_off([self.a, self.b]))


class Worktree(unittest.TestCase):
    """A linked worktree goes away, and what it installed breaks: it installs only into a test's temporary home."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.linked, self.main = os.path.join(self.tmp, "linked"), os.path.join(self.tmp, "main")
        os.makedirs(self.linked)
        os.makedirs(os.path.join(self.main, ".git"))
        with open(os.path.join(self.linked, ".git"), "w", encoding="utf-8") as f:
            f.write(f"gitdir: {self.main}/.git/worktrees/linked\n")
        self.real = os.path.join(os.path.dirname(os.path.realpath(tempfile.gettempdir())), "not-temporary")

    def test_refused_outside_the_temporary_folder(self):
        why = modules.worktree_refusal([self.tmp, self.real], self.linked)
        self.assertIn(self.real, why)
        self.assertIn(self.main, why)       # where to run it from

    def test_allowed(self):
        self.assertEqual(modules.worktree_refusal([self.tmp], self.linked), "")
        self.assertEqual(modules.worktree_refusal([self.real], self.main), "")
        self.assertEqual(modules.worktree_refusal([self.real], self.tmp), "")      # a downloaded copy


if __name__ == "__main__":
    unittest.main()

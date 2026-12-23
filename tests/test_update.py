"""scripts/update.py, my-update: an installation goes from a made-up version to another and back, with a local origin, in a home of
its own. The two differ in hooks (a guard each that the other does not have), commands, mods, layouts, rules, settings, the text of
the block, the choices (the later one adds a line) and the record (another field). The update runs in this process, where it can be
stopped at any step; the installers it calls are processes, as always."""
import contextlib, io, json, os, re, shlex, shutil, signal, stat, subprocess, sys, tempfile, threading, time, types, unittest
from unittest import mock
import _checkout
import _home
from _marks import slow
from _platform import executable, posix_only, rmtree
from _pty import on_a_pty

COMMON = ("secrets_guard.py", "publish_gate.py", "remote_gate.py", "shared_checkout.py")
GUARDS = {"v0.1.0": {*COMMON, "old_guard.py"}, "v0.2.0": {*COMMON, "new_guard.py"}}
KEY = "sk-made-up-0123456789"       # a key of the person's, in env of settings.json
NOTES = "# Changelog\n\n## Unreleased\n\n- Nothing yet\n\n## v0.2.0\n\n- The new command\x1b[31m\n\n## v0.1.0\n\n- The first one\n"
CHOICES = "module.guards=on\nmodule.parallel=on\nmodule.tests=on\n"
# Cuts an installer, and the update that runs it, short after so many operations: what a power cut does.
CUT = """

def _counted(do):
    def one(self):
        name = os.environ.get("TEST_CUT")
        if name and not isinstance(self, Folder):
            with open(name) as f:
                left = int(f.read()) - 1
            with open(name, "w") as f:
                f.write(str(left))
            if left == -1:
                os.kill(int(os.environ["TEST_PARENT"]), 9)
                os.kill(os.getpid(), 9)
        return do(self)
    return one


for _c in (Write, Link, Move):
    _c.do = _counted(_c.do)
"""


def change(path, *pairs):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for old, new in pairs:
        assert old in text, (path, old)
        text = text.replace(old, new, 1)
    _checkout.write(path, text)


def make_version(top, name):
    """What only this version has, in a checkout made by _checkout.make."""
    who = "old" if name == "v0.1.0" else "new"
    file = os.path.join(top, "claude", "settings.my-herdr.json")
    with open(file, encoding="utf-8") as f:
        settings = json.load(f)
    settings["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [
        {"type": "command", "command": 'python3 -I "{{REPO}}/claude/hooks/%s_guard.py"' % who, "timeout": 10}]})
    settings["permissions"].setdefault("ask", []).append(f"Bash({who}-thing*)")
    settings["permissions"]["deny"].append(f"Read(**/.{who}-secret)")
    settings[who + "Setting"] = who
    _checkout.write(file, json.dumps(settings, indent=2) + "\n")
    _checkout.write(os.path.join(top, "claude", "hooks", who + "_guard.py"), _checkout.GUARD)
    # The settings program tries each guard with a made-up call.
    change(os.path.join(top, "scripts", "claude-settings.py"), ('    return {"secrets_guard.py":', f'    return {{"{who}_guard.py": bash("x"), "secrets_guard.py":'))
    file = os.path.join(top, "herdr", "mods", "my-commands", "commands.json")
    with open(file, encoding="utf-8") as f:
        commands = json.load(f)
    commands["commands"].append({"name": f"{who}-command"})
    _checkout.write(file, json.dumps(commands))
    _checkout.write(os.path.join(top, "scripts", f"{who}-command.sh"), "#!/bin/sh\n")
    _checkout.write(os.path.join(top, "herdr", "mods", f"{who}-mod", "mod.json"), "{}")
    _checkout.write(os.path.join(top, "claude", "skills", f"{who}-skill", "SKILL.md"), who)
    _checkout.write(os.path.join(top, "herdr", "layouts", f"{who}.json"), "{}")
    _checkout.write(os.path.join(top, "claude", "global", "10-core.md"), f"the block of the {who} one\n")
    with open(os.path.join(top, "scripts", "modules.tsv"), "a", encoding="utf-8", newline="\n") as f:
        for row in (("guards", "hook", f"{who}_guard.py", f"claude/hooks/{who}_guard.py"), ("core", "command", f"{who}-command", f"scripts/{who}-command.sh"),
                    ("core", "mod", f"{who}-mod", f"herdr/mods/{who}-mod"), ("core", "skill", f"{who}-skill", f"claude/skills/{who}-skill")):
            f.write("\t".join((*row, "-")) + "\n")
    if who == "new":
        os.chmod(os.path.join(top, "scripts", "fric.sh"), 0o755)        # only that changes in it
        change(os.path.join(top, "scripts", "installed.py"), ('"checkout": checkout, "origin": origin}', '"checkout": checkout, "origin": origin, "since": "0.2"}'))
        change(os.path.join(top, "scripts", "link.sh"), ("\nset -eu\n", '\nset -eu\nP="${XDG_CONFIG_HOME:-$HOME/.config}/my-herdr/preferences"\n'
                                                         'grep -q "^# the new one" "$P" || echo "# the new one" >> "$P"\n'))


@posix_only("the installers of native Windows, and my-update's part there, are another program")
class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = os.path.realpath(tempfile.mkdtemp())
        cls.addClassCleanup(rmtree, cls.temp)
        cls.home, cls.top, cls.origin, work, cls.saved = (os.path.join(cls.temp, n) for n in ("home", "my-herdr", "origin.git", "work", "saved"))
        fakes = os.path.join(cls.temp, "fakes")
        os.makedirs(fakes)
        executable(os.path.join(fakes, "hc"), '#!/bin/sh\necho \'{"terminals": [{"address": "t1", "agent": "claude-code", "state": "live"}, '
                                              '{"address": "t2", "agent": null, "state": "live"}]}\'\n')
        # Not the PATH of this session: powershell.exe is in it on WSL.
        path = dict.fromkeys([fakes, *(os.path.dirname(shutil.which(p)) for p in ("git", "python3", "sh"))])
        cls.env = _home.home_env(cls.home, {"PATH": os.pathsep.join(path), "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
                                            "TMPDIR": cls.temp, "GIT_AUTHOR_NAME": "x", "GIT_AUTHOR_EMAIL": "x@example.com",
                                            "GIT_COMMITTER_NAME": "x", "GIT_COMMITTER_EMAIL": "x@example.com"})
        os.makedirs(work)
        cls.git("init", "-q", "-b", "main", at=work)
        for name in ("v0.1.0", "v0.2.0"):
            for entry in os.listdir(work):
                if entry != ".git":
                    rmtree(os.path.join(work, entry)) if os.path.isdir(os.path.join(work, entry)) else os.unlink(os.path.join(work, entry))
            _checkout.make(work)
            make_version(work, name)
            _checkout.write(os.path.join(work, ".gitignore"), "*.local\n__pycache__/\n")
            _checkout.write(os.path.join(work, "CHANGELOG.md"), NOTES)
            _checkout.write(os.path.join(work, "scripts", "reload.sh"), 'echo reloaded >> "$HOME/reloads"\n')
            _checkout.write(os.path.join(work, "herdr", "config", "settings.json"), '{"zoom": 1}\n')
            if name == "v0.1.0":
                _checkout.write(os.path.join(work, "old.local"), "of the version, though .gitignore hides it\n")
            with open(os.path.join(work, "scripts", "installed.py"), "a", encoding="utf-8", newline="\n") as f:
                f.write(CUT)
            cls.commit(work, name, "-f")
        for name, file, text in (("v0.3.0-rc1", "claude/hooks/secrets_guard.py", "import nothing_like_this\n"),     # a guard that does not work
                                 ("v0.3.0-rc2", "notes.local", "of the version\n"),     # one that .gitignore hides
                                 ("v0.3.0-rc3", "scripts/update.py", None)):     # no way back
            cls.git("switch", "-q", "--detach", "v0.2.0", at=work)
            if text is None:
                change(os.path.join(work, file), ('if __name__ == "__main__":', 'if __name__ == "__main__":\n    raise SystemExit(3)\nif __name__ == "__main__":'))
            else:
                _checkout.write(os.path.join(work, *file.split("/")), text)
            cls.commit(work, name, "-f")
        cls.git("switch", "-q", "main", at=work)
        cls.git("clone", "-q", "--bare", work, cls.origin, at=cls.temp)
        cls.git("clone", "-q", cls.origin, cls.top, at=cls.temp)
        cls.git("switch", "-q", "--detach", "v0.1.0")
        cls.commits = {v: cls.git("rev-parse", v + "^{commit}").strip() for v in ("v0.1.0", "v0.2.0")}
        os.makedirs(cls.home)
        cls.theirs()
        cls.sh("link.sh")
        cls.save_as("installed")
        cls.program = cls.load(cls.top)

    @classmethod
    def commit(cls, at, tag, *how):
        cls.git("add", "-A", *how, at=at)
        cls.git("commit", "-q", "-m", tag, at=at)
        cls.git("tag", *(["-a", "-m", tag] if tag == "v0.2.0" else []), tag, at=at)

    def withdrawn(self, name, moved=False):
        """origin does not have that version any more, or it is another commit there, until the test ends."""
        sha = self.git("rev-parse", "refs/tags/" + name, at=self.origin).strip()
        self.addCleanup(self.git, "update-ref", "refs/tags/" + name, sha, at=self.origin)
        self.git("update-ref", *(("refs/tags/" + name, self.commits["v0.1.0" if name == "v0.2.0" else "v0.2.0"]) if moved else ("-d", "refs/tags/" + name)),
                 at=self.origin)

    @classmethod
    def git(cls, *args, at=None):
        r = subprocess.run(["git", "-C", at or cls.top, *args], env=cls.env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise AssertionError((args, r.stderr))
        return r.stdout

    @classmethod
    def sh(cls, script, *args, code=0, **env):
        r = subprocess.run(["sh", os.path.join(cls.top, "scripts", script), *args], env={**cls.env, **env}, capture_output=True, text=True, timeout=300,
                           stdin=subprocess.DEVNULL)
        if r.returncode != code:
            raise AssertionError((script, r.returncode, r.stdout, r.stderr))
        return r.stdout + r.stderr

    @classmethod
    def put(cls, name, what, top=None):
        _checkout.write(os.path.join(top or cls.home, *name.split("/")), what if isinstance(what, str) else json.dumps(what, indent=2) + "\n")

    @classmethod
    def theirs(cls):
        """A person with things of their own in every place we write in, and two profiles."""
        cls.put(".config/my-herdr/preferences", CHOICES)
        cls.put(".config/my-herdr/second-profile", "~/.claude-two\n")
        cls.put(".claude/settings.json", {
            "env": {"MADE_UP_KEY": KEY}, "permissions": {"deny": ["Read(~/mine/**)"], "ask": ["Bash(mine*)"]},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "/usr/bin/mine"}]}]}})
        cls.put(".claude/CLAUDE.md", "mine\n")
        cls.put(".claude/skills/mine/SKILL.md", "mine")
        cls.put(".claude/skills/new-skill/SKILL.md", "a skill of theirs with the name of one of the new version")
        cls.put(".claude-two/CLAUDE.md", "mine too\n")
        cls.put(".codex/AGENTS.md", "mine for Codex\n")
        cls.put(".config/herdr-app/keys.json", {"mine": 1})
        cls.put(".config/herdr-app/programs.json", {"programs": {"lazygit": {"name": "Git"}}})
        cls.put(".local/bin/mine", "#!/bin/sh\n")
        cls.put(".local/bin/new-command", "#!/bin/sh\necho a command of theirs with the name of a new one\n")
        cls.put("notes.local", "theirs, hidden by .gitignore\n", cls.top)
        cls.put("untracked.txt", "theirs\n", cls.top)

    @classmethod
    def save_as(cls, name):
        for what in ("home", "my-herdr"):
            rmtree(os.path.join(cls.saved, name, what))
            shutil.copytree(os.path.join(cls.temp, what), os.path.join(cls.saved, name, what), symlinks=True)

    def back_to(self, name):
        for what in ("home", "my-herdr"):
            rmtree(os.path.join(self.temp, what))
            shutil.copytree(os.path.join(self.saved, name, what), os.path.join(self.temp, what), symlinks=True)

    def setUp(self):
        self.back_to("installed")
        self.addCleanup(lambda: self.assertFalse([n for n in os.listdir(self.temp) if n.startswith("my-herdr-update-")], "the trial left something"))

    @classmethod
    def load(cls, top):
        """The my-update of that checkout, as if in a process of this environment."""
        with mock.patch.object(_checkout, "NAMES", _checkout.NAMES):
            return _checkout.load(top, cls.env).update

    def at(self, name):
        return os.path.join(self.home, *name.split("/"))

    def text(self, name):
        with open(self.at(name), encoding="utf-8") as f:
            return f.read()

    def json(self, name):
        return json.loads(self.text(name))

    def everything(self):
        """{path: (mode, what it has, or the target of a link)} of the home and of the checkout, with what tells one run from
        another out: dates, the order of what is in a settings file, and our own .bak."""
        out = {}
        for root in (self.home, self.top):
            for folder, folders, names in os.walk(root):
                folders[:] = [f for f in folders if os.path.join(folder, f) not in (self.at(".cache"), os.path.join(self.top, ".git")) and f != "__pycache__"]
                for path in (os.path.join(folder, n) for n in folders + names):
                    if path.endswith(".bak") or path == self.at("reloads"):
                        continue
                    mode, what = os.lstat(path).st_mode, None
                    if stat.S_ISREG(mode):
                        with open(path, "rb") as f:
                            what = f.read()
                        if path.endswith(("/settings.json", "/installed.json", "/programs.json")):
                            with contextlib.suppress(ValueError):
                                what = in_order(json.loads(what))
                        if path.endswith("/update.json"):       # the copies in it have dates
                            what = {k: x for k, x in json.loads(what).items() if k in ("checkout", "state", "from", "to", "up")}
                        if path.endswith("/installed.json") and isinstance(what, dict):
                            what["units"] = [u for u in what["units"] if u["kind"] != "copy"]
                    elif stat.S_ISLNK(mode):
                        what = os.readlink(path)
                    out[os.path.relpath(path, self.temp)] = stat.S_IMODE(mode), what
        out["git"] = self.git("status", "--porcelain"), self.git("rev-parse", "HEAD"), self.git("branch", "--show-current"), self.git("stash", "list")
        return out

    def same(self, got, want, msg=None):
        other = [p for p in sorted({*got, *want}) if got.get(p) != want.get(p)]
        if other:
            self.fail(f"{msg or ''}\n" + "\n".join(f"{p}:\n  " + "\n  ".join(x[:300] for x in differ(got.get(p), want.get(p))[:8]) for p in other[:8]))

    def update(self, *args, code=0, answer="y", terminal=True, program=None, **env):
        """The program, in this process. answer: what the person says, or a function of the question."""
        program, out, asked = program or self.program, io.StringIO(), []
        program.TOP = self.top
        program.claude_account._labels.clear()

        def reply(question):
            asked.append(question)
            return answer(question) if callable(answer) else answer
        def call(argv, **how):      # what an installer says goes with the rest
            r = subprocess.run(argv, **{**how, "stdin": subprocess.DEVNULL}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)
            out.write(r.stdout)
            return r.returncode
        with mock.patch.dict(os.environ, {**self.env, **env}, clear=True), mock.patch.object(program.modules, "at_terminal", lambda: terminal), \
                mock.patch("builtins.input", reply), mock.patch.object(program.subprocess, "call", call), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = program.main(list(args))
        if code is not None:
            self.assertEqual(got, code, out.getvalue())
        return types.SimpleNamespace(code=got, out=out.getvalue(), asked=asked)

    def journey(self):
        return self.json(".config/my-herdr/update.json")

    def guarded(self, msg=None):
        """No profile is without guards: all the ones of a version are there. One whose script is not there blocks, and that is safe."""
        found = [self.program.modules.scripts_in(self.json(name + "/settings.json")) for name in (".claude", ".claude-two")]
        for guards in found:
            self.assertTrue(any(guards >= want for want in GUARDS.values()), (msg, guards))
        return found

    def dead(self):
        """The hooks of ours whose script is not there: each one stops every call."""
        scripts = [self.program.modules.script_of(h["command"]) for name in (".claude", ".claude-two")
                   for _, _, h in self.program.modules.hooks_of(self.program.modules.read_settings(self.at(name)))]
        return {s[1] for s in scripts if s and not os.path.isfile(s[1])}

    def away(self, name, linked=True):
        """That file or folder is a link to a disk, which is not mounted any more. linked: it was installed with that link."""
        os.makedirs(self.at("disk"))
        os.rename(self.at(name), self.at("disk/it"))
        os.symlink(self.at("disk/it"), self.at(name))
        if linked:
            self.sh("link.sh")
        os.rename(self.at("disk"), self.at("not mounted"))

    def linked(self):
        """A new installation where the settings of the second profile were already a link to a file of another name. Gives that file."""
        rmtree(self.home)
        file = self.at("dotfiles/claude.json")
        self.put("dotfiles/claude.json", {})
        self.put(".config/my-herdr/preferences", CHOICES)
        self.put(".config/my-herdr/second-profile", "~/.claude-two\n")
        for name in (".claude", ".claude-two"):
            os.makedirs(self.at(name))
        os.symlink(file, self.at(".claude-two/settings.json"))
        self.sh("link.sh")
        return file

    def by_hand(self, msg):
        """What update.json says, word by word."""
        lines = self.journey()["by_hand"]
        first = next(n for n, line in enumerate(lines) if line.endswith("to go back:")) + 1
        for line in lines[first:first + 3]:
            rmtree(os.path.join(self.top, "scripts", "__pycache__"))        # all this is in one second, and by hand it is not
            r = subprocess.run(["sh", "-c", line], env=self.env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
            self.assertEqual(r.returncode, 0, (msg, line, r.stdout, r.stderr))
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.1.0"], msg)
        self.assertEqual(self.dead(), set(), msg)
        for guards in self.guarded(msg):
            self.assertLessEqual(GUARDS["v0.1.0"], guards, msg)


def differ(a, b):
    """Where two of those differ: + only the first one has it, - only the second."""
    if isinstance(a, tuple) and isinstance(b, tuple) and len(a) == len(b):
        return [x for one, two in zip(a, b) if one != two for x in differ(one, two)]
    if isinstance(a, dict) and isinstance(b, dict):
        return [f"{k}: {x}" for k in sorted({*a, *b}) if a.get(k) != b.get(k) for x in differ(a.get(k), b.get(k))]
    if isinstance(a, list) and isinstance(b, list):
        return [f"+ {x}" for x in a if x not in b] + [f"- {x}" for x in b if x not in a]
    return [f"+ {a}", f"- {b}"]


def in_order(what):
    """A JSON with its lists in order, and without what a second installation writes another way."""
    if isinstance(what, dict):
        return {k: in_order(v) for k, v in what.items() if k not in ("time", "earlier")}
    return sorted(map(in_order, what), key=lambda x: json.dumps(x, sort_keys=True)) if isinstance(what, list) else what


class There(Case):
    def test_there_and_back(self):
        before = self.everything()
        r = self.update()
        for said in ("from v0.1.0 to v0.2.0", "origin: " + self.origin, "- The new command[31m", "1 open in herdr: t1 (claude-code)",
                     "does not have these guards, and nothing will do what they do now: old_guard.py", "Agents will stop for some seconds"):
            self.assertIn(said, r.out)
        self.assertNotIn("The first one", r.out)
        self.assertNotIn(KEY, r.out)
        self.assertEqual(r.asked, ["Go on? [y/N] "])
        self.assertEqual(self.text("reloads"), "reloaded\n")
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.2.0"])
        self.assertEqual(self.guarded(), [GUARDS["v0.2.0"] | self.others()] * 2)
        now = self.everything()
        # What is theirs is as it was; what is ours is what the new one puts on a computer where the old one never was.
        self.assertTrue(self.text(".config/my-herdr/preferences").endswith("# the new one\n"))
        self.assertEqual(self.text(".claude/skills/new-skill/SKILL.md")[:16], "a skill of their")
        self.assertIn("of theirs", self.text(".local/bin/new-command"))
        self.assertFalse([p for p in now if "old" in os.path.basename(p) and p.startswith("home/")])
        self.assertTrue(os.path.islink(self.at(".config/herdr-app/mods/new-mod")))
        self.assertEqual(self.journey()["state"], "done")
        self.assertFalse(os.path.exists(self.at(".cache/my-herdr/update/program")))
        self.assertEqual(self.update().out, "my-herdr is already in the last version, v0.2.0\n")
        self.same(self.everything(), now)
        self.assertIn("What goes away:\n## v0.2.0", self.update("--back").out)
        self.same(self.everything(), before)
        self.assertEqual(self.guarded(), [GUARDS["v0.1.0"] | self.others()] * 2)
        self.assertIn("there is no update to go back from", self.update("--back", code=1).out)

    def others(self):
        return {n for n in self.program.modules.scripts_in(self.program.modules.read_settings(self.at(".claude")))
                if not n.endswith(("_guard.py", "_gate.py")) and n != "shared_checkout.py"} | {"shared_checkout.py"}

    def test_without_guards_because_the_person_turned_them_off(self):
        self.put(".config/my-herdr/preferences", CHOICES.replace("guards=on", "guards=off"))
        program, out = _checkout.load(self.top, self.env), io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(program.modules, "confirm_guards_off", lambda lost: True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(program.main([]), 0, out.getvalue())
        before = self.everything()
        self.update()
        guards = {*GUARDS["v0.1.0"], *GUARDS["v0.2.0"]}
        self.assertFalse(guards & self.program.modules.scripts_in(self.json(".claude/settings.json")))
        self.update("--back")
        self.same(self.everything(), before)

    def test_the_files_we_write_in_became_links_or_files_again(self):
        names = (".claude/settings.json", ".claude/CLAUDE.md")
        for linked in (False, True):
            with self.subTest("a file again" if linked else "a link"):
                self.back_to("installed")
                if linked:
                    rmtree(self.home)
                    self.theirs()
                os.makedirs(self.at("dotfiles"))

                def move():
                    for name in names:
                        os.rename(self.at(name), self.at("dotfiles/" + os.path.basename(name)))
                        os.symlink(self.at("dotfiles/" + os.path.basename(name)), self.at(name))
                move()
                if linked:
                    self.sh("link.sh")
                    for name in names:
                        os.replace(self.at("dotfiles/" + os.path.basename(name)), self.at(name))
                before = self.everything()
                self.update()
                self.assertEqual(self.dead(), set())
                self.assertIn("the block of the new one", self.text(".claude/CLAUDE.md"))
                self.update("--back")
                after = self.everything()
                for tree in (before, after):        # it has the names of now
                    del tree["home/.config/my-herdr/installed.json"]
                self.same(after, before)
                self.assertEqual({u["file"] for u in self.json(".config/my-herdr/installed.json")["units"] if u["kind"] in ("hook", "rule", "setting", "block", "entry")},
                                 {os.path.realpath(self.at(n)) for n in (*names, ".claude-two/settings.json", ".claude-two/CLAUDE.md")})

    def test_it_is_as_a_new_installation_of_that_version(self):
        self.update()
        got = self.everything()
        rmtree(self.home)
        os.makedirs(self.home)
        self.theirs()
        for key in ("pull.rebase", "rebase.autoStash"):
            self.git("config", "--local", "--unset", key)
        self.sh("link.sh")
        clean = self.everything()
        for tree in (got, clean):       # a rule to deny is never taken out going forward, and the checkout did not move here
            tree.pop("home/.config/my-herdr/update.json", None)
            for name in ("home/.claude/settings.json", "home/.claude-two/settings.json"):
                tree[name][1]["permissions"]["deny"] = [r for r in tree[name][1]["permissions"]["deny"] if "old-secret" not in r]
            record = tree["home/.config/my-herdr/installed.json"][1]
            record["units"] = [{**u, "since": "0.2"} for u in record["units"] if "old-secret" not in u.get("rule", "")]     # git's are not written again
        self.same(got, clean)


class Refused(Case):
    """Every reason not to go on. None of them changes a file, and none asks anything."""
    def refused(self, why, *args, **how):
        before = self.everything()
        r = self.update(*args, code=1, **how)
        self.assertIn(why, r.out)
        self.assertEqual(r.asked, [])
        self.same(self.everything(), before, why)
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))
        return r.out

    def test_the_state_of_the_checkout(self):
        def edited():
            self.put("scripts/fric.sh", "# mine\n", self.top)

        def hidden_edit():
            self.git("update-index", "--assume-unchanged", "scripts/fric.sh")
            edited()

        def staged():
            self.git("add", "untracked.txt")

        def own_commit(branch=("main",)):
            self.git("switch", "-q", *branch)
            edited()
            self.git("commit", "-q", "-am", "mine")

        def ahead():
            own_commit()
            self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        in_git = lambda name: lambda: _checkout.write(os.path.join(self.top, ".git", name), "x\n")
        for change, why in (
                (edited, "have changes that are not in a commit: scripts/fric.sh"), (hidden_edit, "have changes that are not in a commit: scripts/fric.sh"),
                (staged, "not in a commit: untracked.txt"), (in_git("MERGE_HEAD"), "a merge or a rebase half done"),
                (in_git("rebase-merge/x"), "a merge or a rebase half done"), (in_git("index.lock"), "another git is at work"),
                (own_commit, "has commits that are only here"), (lambda: own_commit(("-c", "mine")), "is in mine ("),
                (ahead, "main has changes that v0.2.0, the last version, does not have yet"),
                (lambda: self.git("remote", "remove", "origin"), "has no origin"),
                (lambda: self.git("tag", "-f", "v0.2.0", "v0.1.0"), "v0.2.0: that tag is another commit in origin now"),
                (lambda: self.git("switch", "-q", "--detach", "v0.3.0-rc1"), "is later. To go to it all the same: my-update --to v0.2.0")):
            with self.subTest(why):
                self.back_to("installed")
                change()
                self.refused(why)

    def test_a_file_of_theirs_in_the_way(self):
        for name, args in (("scripts/new-command.sh", ()), ("scripts/new-command.sh/theirs", ()), ("herdr/mods/new-mod", ()),
                           ("notes.local", ("--to", "v0.3.0-rc2"))):     # .gitignore hides the last one
            with self.subTest(name):
                self.back_to("installed")
                self.put(name, "theirs\n", self.top)
                self.assertIn("yours would be lost: " + name, self.refused("has files where you have others", *args))

    def test_what_is_installed(self):
        path = self.at(".config/my-herdr/installed.json")

        def record(change):
            got = self.json(".config/my-herdr/installed.json")
            change(got)
            self.put(".config/my-herdr/installed.json", got)
        for change, why in ((lambda: os.unlink(path), "nothing says what is installed"), (lambda: _checkout.write(path, "{"), "cannot be read"),
                            (lambda: record(lambda r: r.update(v=2)), "was written by a newer my-herdr"),
                            (lambda: record(lambda r: [u.update(checkout="/another") for u in r["units"]]), "what is installed is of /another"),
                            (lambda: self.put(".claude/settings.json", {**self.json(".claude/settings.json"), "disableAllHooks": True}), '"disableAllHooks": true'),
                            (lambda: os.unlink(self.at(".config/my-herdr/second-profile")), "is installed in " + self.at(".claude-two/settings.json"))):
            with self.subTest(why):
                self.back_to("installed")
                change()
                self.refused(why)

    def test_what_is_inside_a_folder_in_the_way(self):
        """A link to a folder, and a folder that cannot be read, where a version has a file."""
        self.put("thing/closed/theirs", "theirs\n", self.top)
        os.symlink(self.home, os.path.join(self.top, "thing", "link"))
        os.chmod(os.path.join(self.top, "thing", "closed"), 0)
        self.addCleanup(os.chmod, os.path.join(self.top, "thing", "closed"), 0o700)
        self.program.TOP = self.top
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertEqual([n[:12] for n in self.program.in_the_way({"thing": ""})], ["thing/closed", "thing/link"])

    def say_unlink(self, **env):
        """my-unlink --force, and the code that a person types."""
        program, out = _checkout.load(self.top, {**self.env, **env}), io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, **env}, clear=True), mock.patch.object(program.modules, "confirm_guards_off", lambda lost: True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(program.main(["--unlink", "--force"]), 0, out.getvalue())

    def test_a_profile_that_is_not_seen_and_each_way_out(self):
        """What the message says, done as it says it. The settings of the profile may be a link to a file of another name."""
        second = self.at(".config/my-herdr/second-profile")
        for linked in (False, True):
            with self.subTest("second-profile", linked=linked):
                self.back_to("installed")
                file = self.linked() if linked else self.at(".claude-two/settings.json")
                os.unlink(second)
                out = self.refused(f"is installed in {file}, the settings of a Claude Code profile")
                self.assertIn(f"write the folder of that profile in {second}, and run my-update again", out)
                self.put(".config/my-herdr/second-profile", self.at(".claude-two") + "\n")
                self.update()
                self.assertEqual(self.dead(), set())
        with self.subTest("my-unlink"):
            self.back_to("installed")
            os.unlink(second)
            out = self.refused("If you do not want my-herdr there any more: CLAUDE_CONFIG_DIR=<the folder of that profile> my-unlink --force, and then sh ")
            self.say_unlink(CLAUDE_CONFIG_DIR=self.at(".claude-two"))
            subprocess.run(["sh", "-c", out.strip().rpartition("and then ")[2]], env=self.env, capture_output=True, timeout=300, stdin=subprocess.DEVNULL, check=True)
            self.update()
            self.assertEqual(self.dead(), set())
            self.assertFalse(self.program.modules.scripts_in(self.program.modules.read_settings(self.at(".claude-two"))))
        with self.subTest("the settings were a link, and a copy took its place"):
            self.back_to("installed")
            settings, other = self.at(".claude/settings.json"), self.at("dotfiles/settings.json")
            os.makedirs(self.at("dotfiles"))
            os.rename(settings, other)
            os.symlink(other, settings)
            self.sh("link.sh")
            os.unlink(settings)
            shutil.copy2(other, settings)
            out = self.refused("is installed in " + other)
            self.say_unlink(CLAUDE_CONFIG_DIR=self.at("dotfiles"))
            subprocess.run(["sh", "-c", out.strip().rpartition("and then ")[2]], env=self.env, capture_output=True, timeout=300, stdin=subprocess.DEVNULL, check=True)
            self.update()
            self.assertEqual(self.dead(), set())
            self.assertFalse(self.program.modules.scripts_in(self.json("dotfiles/settings.json")))
        with self.subTest("the one of this terminal is the second one"):
            self.back_to("installed")
            os.unlink(second)
            there = {"CLAUDE_CONFIG_DIR": self.at(".claude-two")}
            self.assertIn(f"write {self.at('.claude-two')} in {second}", self.refused("is installed in " + self.at(".claude/settings.json"), **there))
            self.put(".config/my-herdr/second-profile", self.at(".claude-two") + "\n")
            self.update(**there)
            self.assertEqual(self.dead(), set())
        with self.subTest("the only one"):
            self.back_to("installed")
            os.unlink(second)
            os.makedirs(self.at(".claude-x"))
            self.say_unlink(CLAUDE_CONFIG_DIR=self.at(".claude-two"))
            self.sh("link.sh")
            out = self.refused("CLAUDE_CONFIG_DIR=<the folder of that profile> my-update", CLAUDE_CONFIG_DIR=self.at(".claude-x"))
            self.assertNotIn("second-profile", out)
            self.update(CLAUDE_CONFIG_DIR=self.at(".claude"))
            self.assertEqual(self.dead(), set())

    def test_a_link_to_nothing(self):
        """A disk that is not mounted: its settings would come back with the hooks of the version before."""
        for name in (".claude/settings.json", ".claude", ".config/herdr-app"):
            for way, linked in ((), False), ((), True), (("--back",), False):
                with self.subTest(name, way=way, linked_before=linked):
                    self.back_to("installed")
                    if way:
                        with mock.patch.object(self.program, "try_out"):
                            self.update()
                    self.away(name, linked)
                    before = self.everything()
                    r = self.update(*way, code=1)
                    self.assertIn(self.at(name) + " leads to nothing now", r.out)
                    self.assertIn("Then run my-update again", r.out)
                    self.assertEqual(r.asked, [])
                    self.same(self.everything(), before)
                    os.rename(self.at("not mounted"), self.at("disk"))
                    with mock.patch.object(self.program, "try_out"):
                        self.update(*way)
                    self.assertEqual(self.dead(), set())
                    self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.1.0" if way else "v0.2.0"])

    def test_who_runs_it_and_from_where(self):
        self.refused("a person has to run it, at a terminal", terminal=False)
        self.refused("a person has to run it, at a terminal", "--back", terminal=False)
        self.refused("there is no update to go back from", "--back")
        self.refused("origin has no version v9.9.9; it has v0.1.0, v0.2.0, v0.3.0-rc1", "--to", "v9.9.9")
        for name, why in (("installer.lock", "another my-herdr installer is running"), ("update/lock", "another my-update is running")):
            os.makedirs(self.at(".cache/my-herdr/update"), exist_ok=True)
            with mock.patch.dict(os.environ, self.env, clear=True), self.program.installed.lock(name):
                self.refused(why)
        self.git("worktree", "add", "-q", "--detach", os.path.join(self.top, "wt"), "v0.1.0")
        self.git("config", "--local", "core.excludesFile", os.path.join(self.temp, "none"))
        top, self.top = self.top, os.path.join(self.top, "wt")
        try:
            self.assertIn("is a git worktree", self.update(code=1).out)
        finally:
            self.top = top
        for args in (("--force",), ("--to",), ("--to", "0.2.0"), ("--to", "v0.2.0", "--check"), ("--to", "v0.2.0^{}")):
            self.assertIn("my-update --back", self.update(*args, code=2).out)

    def test_what_changes_while_it_is_tried(self):
        """The question and the trial take a while. In that time a file appeared, or was edited."""
        for args, name, where, why in ((("--to", "v0.3.0-rc2"), "notes.local", "_", "yours would be lost: notes.local"),
                                       ((), "scripts/fric.sh", "_", "not in a commit: scripts/fric.sh"),
                                       ((), "scripts/fric.sh", "begin", "these files changed meanwhile: scripts/fric.sh")):
            self.back_to("installed")
            os.unlink(os.path.join(self.top, "notes.local"))
            real = self.program.begin

            def late(*args):
                got = real(*args)
                self.put(name, "theirs\n", self.top)
                return got
            with self.subTest(name, where=where), mock.patch.object(self.program, "begin", late if where == "begin" or name == "notes.local" else real), \
                    mock.patch.object(self.program, "try_out", lambda _: self.put(name, "theirs\n", self.top) if where == "_" and not args else None):
                r = self.update(*args, code=1)
                self.assertIn(why, r.out)
                self.assertNotIn("half done", r.out)
                self.assertNotIn("going back", r.out)
                self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))
                self.assertEqual(self.text("../my-herdr/" + name), "theirs\n")
                self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.1.0"])
                self.guarded()

    def test_no_is_no(self):
        for answer in ("n", "", "yess"):
            before = self.everything()
            r = self.update(code=1, answer=answer)
            self.assertIn("nothing was changed", r.out)
            self.assertNotIn("trying", r.out)
            self.same(self.everything(), before)

    def test_it_is_tried_first(self):
        """With the variables that name the person's folders: the trial does not see them."""
        env = {"CLAUDE_CONFIG_DIR": self.at(".claude"), "HERDR_APP_HOME": self.at(".config/herdr-app"), "CODEX_HOME": self.at(".codex"),
               "XDG_CONFIG_HOME": self.at(".config"), "HC_TERMINAL_ID": "t9"}
        for version, why in (("v0.3.0-rc1", "secrets_guard.py: it did not run"), ("v0.3.0-rc3", "its my-update does not run")):
            before = self.everything()
            r = self.update("--to", version, code=1, **env)
            self.assertIn(f"{version} does not work on this computer, and nothing was changed", r.out)
            self.assertIn(why, r.out)
            self.assertNotIn(KEY, r.out)
            self.same(self.everything(), before)
            self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))
        home = os.path.join(self.temp, "x")
        with mock.patch.dict(os.environ, {**self.env, **env, "GIT_DIR": "x", "WSL_INTEROP": "x", "SSH_AUTH_SOCK": "x", "MY_HERDR_PYTHON": "py"}, clear=True):
            got = self.program.trial_env(home)
        self.assertEqual({k for k in got if k.startswith(("CLAUDE", "CODEX", "HC_", "XDG_", "GIT_", "WSL_", "SSH_"))}, set())
        self.assertEqual({got[k] for k in ("HOME", "USERPROFILE")}, {home})
        self.assertTrue(all(got[k].startswith(home) for k in ("APPDATA", "LOCALAPPDATA", "HERDR_APP_HOME")))
        self.assertEqual(got["MY_HERDR_PYTHON"], "py")


class Check(Case):
    def test_it_changes_nothing_but_the_tags(self):
        self.git("tag", "-d", "v0.2.0")
        before = self.everything()
        r = self.update("--check", terminal=False)
        self.assertRegex(r.out, r"(?s)in place: v0\.1\.0, .*the last version is v0\.2\.0: my-update goes to it\n\n## v0\.2\.0\n\n- The new command")
        self.assertNotIn("The first one", r.out)
        self.assertNotIn("rc1", r.out)
        self.assertEqual(r.asked, [])
        self.assertEqual(self.git("rev-parse", "v0.2.0^{commit}").strip(), self.commits["v0.2.0"])
        self.same(self.everything(), before)
        self.assertFalse(os.path.exists(self.at(".cache/my-herdr/update")))
        self.git("switch", "-q", "main")
        self.assertIn("there is nothing later", self.update("--check", terminal=False).out)

    def test_versions_in_order(self):
        names = ["v0.9.0", "v0.10.0-rc2", "v0.10.0-rc10", "v0.10.0", "v1.0.0-beta", "v1.0.0"]
        self.assertEqual(sorted(reversed(names), key=self.program.key), names)
        for name in ("v1.0", "1.0.0", "v01.0.0", "v1.0.0 ", "v1.0.0-", "v1.0.0-a/b", "--v1.0.0"):
            self.assertIsNone(self.program.NAME.fullmatch(name), name)

    def test_an_address_never_shows_its_password(self):
        self.assertEqual(self.program.no_password("https://me:secret@example.com/x git@example.com:x"), "https://example.com/x git@example.com:x")


class Back(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        case = cls("setUp")
        with mock.patch.object(cls.program, "try_out"):
            case.update()
        cls.save_as("updated")

    def setUp(self):
        super().setUp()
        self.back_to("updated")

    def test_it_stops_if_something_changed(self):
        for change, why in (
                (lambda: self.put(".config/my-herdr/preferences", CHOICES + "module.tests=off\n"), "this has changed, and going back would undo it: your choices"),
                (lambda: self.sh("link.sh", "--add") and self.put(".config/my-herdr/installed.json", {**self.json(".config/my-herdr/installed.json"), "x": 1}),
                 "what is installed"),
                (lambda: self.put("scripts/fric.sh", "# mine\n", self.top), "changes that are not in a commit"),
                (lambda: self.put("old.local", "theirs\n", self.top), "yours would be lost: old.local"),       # .gitignore hides it
                (lambda: self.git("switch", "-q", "--detach", "v0.3.0-rc1"), "the checkout has moved since that update")):
            with self.subTest(why):
                self.back_to("updated")
                change()
                before = self.everything()
                r = self.update("--back", code=1)
                self.assertIn(why, r.out)
                self.assertEqual(r.asked, [])
                self.same(self.everything(), before)

    def test_what_the_person_edited_stays_and_is_named(self):
        settings = self.json(".claude/settings.json")
        settings["newSetting"] = "a-value-of-theirs"
        self.put(".claude/settings.json", settings)
        r = self.update("--back")
        self.assertIn(f"stays: newSetting in {self.at('.claude/settings.json')}: only the other version has it, and it is not as my-herdr left it", r.out)
        self.assertNotIn("a-value-of-theirs", r.out)
        self.assertEqual(self.json(".claude/settings.json")["newSetting"], "a-value-of-theirs")
        self.assertNotIn("newSetting", self.json(".claude-two/settings.json"))

    def test_the_way_is_made_only_in_an_update(self):
        before = self.everything()
        for version, why in (("v0.2.0", "there is no update half done"), ("v0.1.0", "is not in the version of before")):
            self.assertIn(why, subprocess.run(
                [sys.executable, "-I", os.path.join(self.top, "scripts", "install.py"), "--make-way", self.commits[version]], env=self.env,
                capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL).stderr)
        self.same(self.everything(), before)

    def test_running_the_installer_again_does_not_stop_it(self):
        self.sh("link.sh")
        self.update("--back")
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.1.0"])

    def test_from_main_it_goes_back_to_main(self):
        self.back_to("installed")
        self.git("branch", "-f", "main", "v0.1.0")
        self.git("switch", "-q", "main")
        with mock.patch.object(self.program, "try_out"):
            self.update()
            self.update("--back")
        self.assertEqual(self.git("branch", "--show-current").strip(), "main")

    def test_another_worktree_has_main_now(self):
        self.back_to("installed")
        self.git("branch", "-f", "main", "v0.1.0")
        self.git("switch", "-q", "main")
        with mock.patch.object(self.program, "try_out"), mock.patch.object(self.program, "WAITS", (0, 0, None)):
            self.update()
            self.git("worktree", "add", "-q", os.path.join(self.temp, "of-an-agent"), "main")
            self.addCleanup(rmtree, os.path.join(self.temp, "of-an-agent"))
            self.assertIn("When it is free: git switch main", self.update("--back").out)
        self.assertEqual((self.git("rev-parse", "HEAD").strip(), self.git("branch", "--show-current")), (self.commits["v0.1.0"], ""))
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))
        self.guarded()

    def test_what_update_json_says_has_to_be_true(self):
        """The installer of the version it names is going to run, and the person reads its name before: both are what the tags say."""
        journey, commit = self.journey(), self.git("commit-tree", "v0.1.0^{tree}", "-p", "v0.1.0", "-m", "in no version").strip()
        self.git("tag", "v0.1.1", commit)
        for state, args in (("done", ("--back",)), ("check", ())):
            for version in ("v0.1.0", "v0.1.1", ""):
                with self.subTest(state, version=version):
                    self.put(".config/my-herdr/update.json", {**journey, "state": state, "from": {**journey["from"], "commit": commit, "version": version}})
                    r = self.update(*args, code=1)
                    self.assertIn("is not in origin with that name" if version else "is not in origin: it was", r.out)
                    self.assertNotIn("b: back", "".join(r.asked))
                    self.assertEqual(len(r.asked), state == "check")        # it can still go on to the new one
                    self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.2.0"])
        self.git("tag", "-d", "v0.1.1")
        self.put(".config/my-herdr/update.json", {**journey, "from": {**journey["from"], "version": ""}})
        os.rename(self.origin, self.origin + "-away")
        self.addCleanup(os.rename, self.origin + "-away", self.origin)
        r = self.update("--back")       # there is no network
        self.assertRegex(r.out, r"(?s)^origin does not answer: .*the commit \(\w{9}\) and v0\.2\.0 \(\w{9}\), were looked for only .*from v0\.2\.0 to v0\.1\.0\n")
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.1.0"])

    def test_a_version_was_withdrawn(self):
        """The new one: it is the one that a person wants to leave. The one of before is not put in place without asking origin."""
        for moved in (False, True):
            with self.subTest(moved=moved):
                self.back_to("updated")
                self.withdrawn("v0.2.0", moved)
                r = self.update("--back")
                self.assertRegex(r.out, r"(?s)v0\.2\.0 \(\w{9}\), the one that is left behind, is not in origin with that name.*What goes away")
                self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.1.0"])
                self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))
                self.guarded()
                self.doCleanups()
        self.back_to("updated")
        self.withdrawn("v0.1.0")
        before = self.everything()
        r = self.update("--back", code=1)
        self.assertRegex(r.out, r"v0\.1\.0 \(\w{9}\), the one to put in place, is not in origin with that name.*by_hand.*trusts that commit")
        self.assertEqual(r.asked, [])
        self.same(self.everything(), before)
        self.by_hand("as the message says")

    def test_to_an_older_version_by_its_name(self):
        with mock.patch.object(self.program, "try_out"):
            r = self.update("--to", "v0.1.0")
        self.assertIn("That version is older. What goes away:\n## v0.2.0", r.out)
        self.guarded()
        names = {os.path.basename(p) for p in self.everything() if p.startswith("home/")}
        self.assertFalse({"new-mod", "new.json"} & names)
        self.assertLessEqual({"old-mod", "old.json", "old-command"}, names)
        self.assertEqual(self.journey()["previous"]["to"]["version"], "v0.2.0")
        self.update("--back")
        self.assertEqual(self.journey()["to"]["version"], "v0.2.0")
        self.update("--back")
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))

    def test_update_json_does_not_grow_with_each_update(self):
        """It keeps the update of before and no older one, also after one that failed."""
        with mock.patch.object(self.program, "try_out"):
            self.update("--to", "v0.1.0")
            self.update()
            self.assertEqual(self.journey()["previous"]["to"]["version"], "v0.1.0")
            self.assertNotIn("previous", self.journey()["previous"])
            with mock.patch.object(self.program, "verify", side_effect=self.program.Stop("a made-up failure")):
                self.update("--to", "v0.1.0", code=1)
        self.assertEqual((self.journey()["to"]["version"], self.journey()["previous"]["to"]["version"]), ("v0.2.0", "v0.1.0"))
        self.update("--back")
        self.assertEqual(self.journey()["to"]["version"], "v0.1.0")
        self.update("--back")
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))
        self.assertIn("there is no update to go back from", self.update("--back", code=1).out)

    def test_my_unlink_takes_it_with_the_record(self):
        out = self.unlink()
        self.assertIn("- " + self.at(".config/my-herdr/update.json"), out)
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))
        self.nothing_left()

    def nothing_left(self):
        """But the rule to deny that only the old version had: no program takes one out that it does not know."""
        self.assertEqual({u.get("rule", u["kind"]) for u in self.json(".config/my-herdr/installed.json")["units"]}, {"Read(**/.old-secret)"})

    def unlink(self):
        program, out = _checkout.load(self.top, self.env), io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(program.modules, "confirm_guards_off", lambda lost: True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(program.main(["--unlink", "--force"]), 0, out.getvalue())
        return out.getvalue()

    def test_half_done_the_installers_and_my_unlink_say_it(self):
        journey = self.journey()
        self.put(".config/my-herdr/update.json", {**journey, "state": "check"})
        said = f"an update of my-herdr from v0.1.0 to v0.2.0 was left half done in {self.top}: run my-update"
        self.assertIn(said, self.sh("link.sh", "--dry-run"))
        self.assertIn(said, self.update("--check", terminal=False).out)
        out = self.unlink()
        self.assertIn(said, out)
        self.assertIn(f"stays: {self.at('.config/my-herdr/update.json')}: an update of {self.top} was left half done", out)
        r = self.update(answer="b")
        self.assertIn("my-unlink took my-herdr out", r.out)
        self.assertNotIn("f: go on", r.asked[0])
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.1.0"])
        self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))
        self.nothing_left()
        self.assertNotIn("the new one", self.text(".config/my-herdr/preferences"))


class Steps(Case):
    """A failure and a cut before and after each step, and short after some operations inside an installer. The trial is left out:
    it has its own tests."""
    STEPS = ("save", "move", "install", "make_way", "give_back", "verify", "reload_window", "end_back")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        patch = mock.patch.object(cls.program, "try_out")
        patch.start()
        cls.addClassCleanup(patch.stop)
        case = cls("setUp")
        cls.before = case.everything()
        with case.at_step(0) as cls.there:
            case.update()
        cls.after = case.everything()
        with case.at_step(0) as cls.back:
            case.update("--back")

    @contextlib.contextmanager
    def at_step(self, n, after=False, do=None, more=None):
        """Does that before or after the nth step; gives the names of the steps there were. more: {n: do}, of later ones."""
        seen, todo = [], {n: do, **(more or {})}

        def wrap(name, real):
            def one(*args, **how):
                seen.append(name)
                here = todo.pop(len(seen), None)
                if here and not after:
                    here()
                got = real(*args, **how)
                if here and after:
                    here()
                return got
            return one
        with contextlib.ExitStack() as stack:
            for name in self.STEPS:
                stack.enter_context(mock.patch.object(self.program, name, wrap(name, getattr(self.program, name))))
            yield seen

    def fail_(self):
        raise self.program.Stop("a made-up failure")

    @staticmethod
    def die():
        os.kill(os.getpid(), signal.SIGKILL)

    def cut(self, *args, n=0, after=False, inside=None, more=None):
        """The update in another process, killed there. Whether it was."""
        env = {}
        if inside is not None:
            env["TEST_CUT"] = os.path.join(self.temp, "left")
            with open(env["TEST_CUT"], "w") as f:
                f.write(str(inside))
        pid = os.fork()
        if not pid:
            with contextlib.suppress(BaseException), self.at_step(n, after, self.die, more):
                self.update(*args, code=None, **env, **({"TEST_PARENT": str(os.getpid())} if env else {}))
            os._exit(0)
        killed, deadline = os.WIFSIGNALED(os.waitpid(pid, 0)[1]), time.monotonic() + 60
        while True:     # the installer it had running dies after it, and has its lock until then
            try:
                with mock.patch.dict(os.environ, self.env, clear=True), self.program.installed.lock():
                    return killed
            except ValueError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.01)

    def ended(self, answer, msg):
        """After a cut: no profile is without guards, and my-update ends it as the person says."""
        self.guarded(msg)
        if not os.path.exists(self.at(".config/my-herdr/update.json")) or self.journey()["state"] == "done":
            return self.same(self.everything(), self.after if os.path.exists(self.at(".config/my-herdr/update.json")) else self.before, msg)
        r = self.update(answer=answer, code=None)
        self.assertEqual(r.code, 0, (msg, r.out))
        self.assertIn("was cut short, in the step: ", r.out)
        self.guarded(msg)
        now, beside = self.everything(), "home/.config/my-herdr/preferences.before-my-herdr"
        if answer == "b" and beside in now:     # cut before it was written down who changed the choices: they are kept
            self.assertEqual(now.pop(beside)[1].decode(), CHOICES + "# the new one\n")
        self.same(now, self.before if answer == "b" else self.after, msg)

    def fails(self, steps):
        for n, after in steps:
            with self.subTest(n=n, after=after, step=self.there[n - 1]):
                self.back_to("installed")
                with self.at_step(n, after, self.fail_):
                    r = self.update(code=None)
                self.assertEqual(r.code, 1, r.out)
                self.assertIn("a made-up failure", r.out)
                self.assertIn("it is in v0.1.0 again, as it was", r.out)
                self.guarded(r.out)
                self.same(self.everything(), self.before, r.out)
                self.assertFalse(os.path.exists(self.at(".config/my-herdr/update.json")))

    def cuts(self, steps, *args, start="installed"):
        killed = 0
        for n, after in steps:
            for answer in ("b", "f"):
                with self.subTest(n=n, after=after, answer=answer):
                    self.back_to(start)
                    killed += self.cut(*args, n=n, after=after)
                    self.ended(answer, (n, after, answer))
        self.assertEqual(killed, 2 * len(steps))

    def of(self, name, steps):
        return steps.index(name) + 1

    def forward(self):
        """The steps up to the last one that can fail: after it, only the window is left."""
        return [(n, after) for n in range(1, self.of("reload_window", self.there)) for after in (False, True)]

    def test_what_the_steps_are(self):
        self.assertEqual(self.there, ["save", "move", "save", "install", "save", "make_way", "save", "verify", "save", "reload_window"])
        self.assertEqual(self.back, ["save", "make_way", "give_back", "save", "move", "save", "install", "save", "make_way", "end_back",
                                     "verify", "reload_window"])

    def test_it_fails_once_the_other_version_is_in(self):
        self.fails([(self.of("make_way", self.there), True), (self.of("verify", self.there), False)])

    def test_it_is_cut_once_the_other_version_is_in(self):
        self.cuts([(self.of("make_way", self.there), True)])

    @slow
    def test_it_fails_at_any_step(self):
        self.fails(self.forward())

    @slow
    def test_it_is_cut_at_any_step(self):
        self.cuts(self.forward())

    @slow
    def test_going_back_is_cut_at_any_step(self):
        self.back_to("installed")
        self.update()
        self.save_as("updated")
        self.cuts([(n, after) for n in range(1, self.of("end_back", self.back) + 1) for after in (False, True)], "--back", start="updated")

    @slow
    def test_going_back_fails_at_any_step_and_later_it_can(self):
        first = self.of("verify", self.there)
        for more in range(1, self.of("end_back", self.back) + 1):
            with self.subTest(more, step=self.back[more - 1]):
                self.back_to("installed")
                with self.at_step(first, False, self.fail_, {first + more: self.fail_}):
                    r = self.update(code=1)
                if more == self.of("make_way", self.back):      # the copy of the program does it instead
                    self.assertIn("it is in v0.1.0 again, as it was", r.out)
                    self.same(self.everything(), self.before, r.out)
                    continue
                self.assertIn("it could not go back to v0.1.0, and it is half done", r.out)
                self.ended("b", r.out)

    @slow
    def test_it_is_cut_inside_an_installer(self):
        """Its own tests cut it at every operation; here, what my-update does after that."""
        killed = 0
        for inside in range(100):
            self.back_to("installed")
            if not self.cut(inside=inside):
                break
            killed += 1
            with self.subTest(inside=inside):
                self.ended("bf"[killed % 2], inside)
        self.assertGreater(killed, 8)

    def test_what_is_behind_a_link_goes_in_the_middle(self):
        self.goes_in_the_middle([(".claude/settings.json", "make_way", "b")])

    @slow
    def test_what_is_behind_a_link_goes_at_any_moment(self):
        self.goes_in_the_middle([(name, step, answer) for name in (".claude/settings.json", ".claude") for step in ("install", "make_way", "verify")
                                 for answer in ("b", "f", "the link goes")])

    def goes_in_the_middle(self, cases):
        """As a disk: neither forward nor back, and nothing of what is there is forgotten. Once it is back, or the link is gone, it ends."""
        disk, gone = self.at("disk"), self.at("not mounted")
        for name, step, then in cases:
            with self.subTest(name, step=step, then=then):
                self.back_to("installed")
                self.away(name)
                os.rename(gone, disk)
                want = {"b": self.everything()}
                self.update()
                want["f"] = self.everything()
                self.back_to("installed")
                self.away(name)
                os.rename(gone, disk)
                with self.at_step(self.of(step, self.there), False, lambda: os.rename(disk, gone)):
                    out = self.update(code=1).out
                self.assertIn(self.at(name) + " leads to nothing now", out)
                self.assertIn("it could not go back to v0.1.0, and it is half done", out)
                r = self.update(code=1)
                self.assertIn("leads to nothing now", r.out)
                self.assertIn("Then run my-update again", r.out)
                self.assertEqual(r.asked, [])
                if then == "the link goes":
                    os.unlink(self.at(name))
                    self.update(answer="f")
                    self.guarded()
                    self.assertEqual(self.dead(), set())
                    self.assertEqual(self.journey()["state"], "done")
                    continue
                os.rename(gone, disk)
                self.update(answer=then)
                self.guarded()
                self.same(self.everything(), want[then])

    def test_a_git_that_was_cut_leaves_a_mix(self):
        """The files of one version and of the other, the locks of git and a program that does not run: its copy goes on."""
        self.assertTrue(self.cut(n=self.of("move", self.there)))
        for name in ("scripts/update.py", "scripts/new-command.sh", "claude/hooks/new_guard.py", "claude/global/10-core.md"):
            self.put(name, self.git("show", "v0.2.0:" + name), self.top)
        os.unlink(os.path.join(self.top, "scripts", "modules.py"))
        for name in ("index.lock", "HEAD.lock"):
            _checkout.write(os.path.join(self.top, ".git", name))
        self.save_as("mixed")
        code, text = self.on_a_terminal("b")
        self.assertEqual(code, 0, text)
        self.same(self.everything(), self.before, text)
        for name in ("scripts/new-command.sh", "scripts/link.sh"):      # one that the person wrote in, tracked or not
            self.back_to("mixed")
            self.put(name, "mine\n", self.top)
            for answer in "bf":
                r = self.update(answer=answer, code=1)
                self.assertIn(name, r.out)
                self.assertEqual(self.text("../my-herdr/" + name), "mine\n")
        os.unlink(os.path.join(self.top, "scripts", "link.sh"))
        self.update(answer="f")
        self.same(self.everything(), self.after)

    def on_a_terminal(self, *answers):
        """The real command, with a person."""
        said = iter(answers)
        return on_a_pty([sys.executable, "-I", os.path.join(self.top, "scripts", "update.py")], self.env, lambda _: next(said), ask=rb"Go on\? \[y/N\] $|leave it as it is $")

    def test_a_file_that_is_busy_for_a_moment(self):
        """git leaves half of it done and fails: it is tried three times, and then it goes back."""
        real, left = self.program.git, []

        def busy(*args, **how):
            if args[0] == "switch" and "-q" in args and left:
                left.pop()
                self.put("scripts/new-command.sh", self.git("show", "v0.2.0:scripts/new-command.sh"), self.top)
                os.path.exists(os.path.join(self.top, "old.local")) and os.unlink(os.path.join(self.top, "old.local"))
                raise self.program.GitFailed("git switch: unable to unlink old: Invalid argument")
            return real(*args, **how)
        for times, code in ((2, 0), (3, 1), (5, 1)):
            self.back_to("installed")
            left[:] = [1] * times
            with self.subTest(times), mock.patch.object(self.program, "git", busy), mock.patch.object(self.program, "WAITS", (0, 0, None)):
                r = self.update(code=code)
                self.assertEqual(left, [])
                self.assertEqual("the checkout could not be put in v0.2.0: git switch: unable to unlink" in r.out, bool(code))
                self.same(self.everything(), self.before if code else self.after, r.out)

    def test_the_copy_is_gone_or_is_not_whole(self):
        self.assertTrue(self.cut(n=self.of("make_way", self.there)))
        self.assertIn("switch --discard-changes --detach " + self.commits["v0.1.0"], "\n".join(self.journey()["by_hand"]))
        self.assertEqual(self.journey()["before"]["preferences"], CHOICES)
        cache = self.at(".cache/my-herdr/update")
        self.assertEqual(stat.S_IMODE(os.stat(cache).st_mode), 0o700)
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(self.program.the_one_that_began(), os.path.join(cache, "program", "scripts", "update.py"))
            _checkout.write(os.path.join(cache, "program", "scripts", "modules.py"), "raise SystemExit(9)\n")
            self.assertIsNone(self.program.the_one_that_began())
        rmtree(os.path.dirname(cache))
        self.ended("b", "without the copy")

    def test_by_hand(self):
        self.assertTrue(self.cut(n=self.of("verify", self.there)))
        self.by_hand("")
        top = "/home/o'brien/my herdr"
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(self.program, "keep_program", str), mock.patch.object(self.program, "TOP", top):
            here = {"commit": "0" * 40, "branch": "", "version": "v0.1.0"}
            lines = self.program.begin(here, here, True, None)["by_hand"]
        self.assertEqual([shlex.split(line)[n] for line, n in zip(lines[3:6], (2, 1, 2))],
                         [top, top + "/scripts/link.sh", top + "/scripts/install.py"])

    @slow
    def test_by_hand_from_any_step(self):
        self.update()
        self.save_as("updated")
        for start, args, steps in (("installed", (), self.there), ("updated", ("--back",), self.back)):
            for n in [n for n, name in enumerate(steps, 1) if name == "save"][:4]:
                self.back_to(start)
                self.assertTrue(self.cut(*args, n=n, after=True))
                with self.subTest(self.journey()["state"]):
                    self.by_hand(self.journey()["state"])

    def test_the_checkout_was_moved_after_the_cut(self):
        """By the person, and then where the message says."""
        self.assertTrue(self.cut(n=self.of("verify", self.there)))
        self.git("switch", "-q", "--detach", "v0.3.0-rc1")
        said = re.search(r"Put it in one of the two \((git switch --detach \w+)\)", self.update(code=1).out)[1]
        self.git(*said.split()[1:])
        self.save_as("moved")
        for answer in "bf":
            with self.subTest(answer):
                self.back_to("moved")
                self.ended(answer, said)
                self.assertEqual(self.dead(), set())
        self.back_to("installed")
        with self.at_step(self.of("make_way", self.there), True, lambda: self.git("switch", "-q", "--detach", "v0.1.0")):
            r = self.update(code=1)
        self.assertIn("the checkout is not in v0.2.0: somebody moved it meanwhile", r.out)
        self.same(self.everything(), self.before, r.out)

    def test_a_version_was_withdrawn_after_the_cut(self):
        """Only the answers that are possible are offered, and nothing goes back by itself to one that origin does not have."""
        self.assertTrue(self.cut(n=self.of("verify", self.there)))
        self.save_as("cut")
        for name, can, cannot in (("v0.2.0", "b", "f"), ("v0.1.0", "f", "b")):
            with self.subTest(name):
                self.back_to("cut")
                self.withdrawn(name)
                r = self.update(answer=cannot, code=1)
                self.assertIn(f"{name} ({self.commits[name][:9]}), the one that is left behind, is not in origin with that name", r.out)
                self.assertIn("left as it is", r.out)
                self.assertRegex(r.asked[0], f"^{can}: ")
                self.assertNotIn(cannot + ": ", r.asked[0])
                self.ended(can, name)
                self.doCleanups()
        self.back_to("cut")
        self.withdrawn("v0.1.0")
        with mock.patch.object(self.program, "verify", side_effect=self.program.Stop("a made-up failure")):
            r = self.update(answer="f", code=1)
        self.assertRegex(r.out, r"(?s)a made-up failure.*the one to put in place, is not in origin with that name.*trusts that commit")
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.commits["v0.2.0"])
        self.guarded()
        self.put(".config/my-herdr/update.json", {**self.journey(), "state": "back-switch"})
        r = self.update(answer="f", code=1)       # to go on, it would have to go back first
        self.assertIn("the one to put in place, is not in origin with that name", r.out)
        self.assertEqual(r.asked, [])

    def test_a_profile_that_this_terminal_does_not_see(self):
        """Step 7 looks at all the ones that the record knows, though step 1 has already stopped it."""
        file = self.linked()
        os.unlink(self.at(".config/my-herdr/second-profile"))
        before = self.everything()
        with mock.patch.object(self.program, "every_profile"):
            r = self.update(code=1)
            self.assertIn("still run what this version does not have: claude/hooks/old_guard.py", r.out)
            with mock.patch.object(self.program, "called_scripts", return_value=set()), mock.patch.object(self.program.claude_account, "guarded_file", return_value=False):
                self.assertIn(file + " is without the guards", self.update(code=1).out)
        self.same(self.everything(), before, r.out)
        self.back_to("installed")
        self.assertTrue(self.cut(n=self.of("verify", self.there)))
        os.unlink(self.at(".config/my-herdr/second-profile"))
        self.assertIn("is installed in " + self.at(".claude-two/settings.json"), self.update(answer="f", code=1).out)

    def test_a_cut_that_only_changed_the_mode_of_a_file(self):
        self.assertTrue(self.cut(n=self.of("move", self.there)))
        os.chmod(os.path.join(self.top, "scripts", "fric.sh"), 0o755)
        self.save_as("mode")
        for answer in "bf":
            with self.subTest(answer):
                self.back_to("mode")
                self.ended(answer, answer)

    def test_a_file_that_is_somewhere_else(self):
        """They put a link to a folder of theirs where the version has one, with the same in it."""
        self.assertTrue(self.cut(n=self.of("move", self.there)))
        self.put("dev/mod.json", "{}")
        os.symlink(self.at("dev"), os.path.join(self.top, "herdr", "mods", "new-mod"))
        for answer in "bf":
            self.update(answer=answer, code=None)
            self.assertEqual(self.text("dev/mod.json"), "{}")

    def test_what_is_written_down_was_lost(self):
        self.assertTrue(self.cut(n=self.of("verify", self.there)))
        self.save_as("lost")
        journey = self.journey()
        self.put(".config/my-herdr/update.json", {**journey, "previous": {"x": 1}})
        self.ended("b", "a broken update of before")
        self.back_to("lost")
        self.put(".config/my-herdr/update.json", {**journey, "checkout": os.path.join(self.temp, "gone")})
        self.assertIn(f"{self.at('.config/my-herdr/update.json')} is of an update of {self.temp}/gone, which is not there", self.update(code=1).out)
        self.back_to("lost")
        os.unlink(self.at(".config/my-herdr/installed.json"))
        r = self.update(answer="b", code=1)
        self.assertIn("nothing says what is installed", r.out)
        self.assertEqual(r.asked, [])
        self.sh("link.sh")
        self.update(answer="b")
        self.assertEqual(self.dead(), set())

    def test_ctrl_c_going_back(self):
        """A terminal gives it to every program of the group, and somebody in a hurry presses it more than once."""
        self.update()

        def pressed():
            for _ in range(4):
                time.sleep(0.05)
                os.killpg(0, signal.SIGINT)
        pid = os.fork()
        if not pid:
            code = 9
            with contextlib.suppress(BaseException):
                os.setsid()
                with self.at_step(self.of("install", self.back), False, threading.Thread(target=pressed).start):
                    code = self.update("--back", code=None).code
            os._exit(code)
        self.assertEqual(os.waitpid(pid, 0)[1], 0)
        self.same(self.everything(), self.before)

    def test_the_window_says_errors(self):
        for text, said in (("Reloaded: my (linux)\nThere are errors", "was reloaded, and it says errors"), ("No other layout", "could not be reloaded"),
                           ("No herdr window is open.", "")):
            out = io.StringIO()
            with mock.patch.object(self.program, "run", lambda *_, **__: (1, text)), contextlib.redirect_stdout(out):
                self.program.reload_window()
            self.assertIn(said, out.getvalue())
            self.assertEqual(bool(said), bool(out.getvalue()))

    def test_the_program_of_the_new_version_does_not_run_any_more(self):
        """Going back, the copy of the one that began takes out what the new one put."""
        def broken():
            real = self.program.make_way

            def once(journey, commit, program):
                if program == self.top:
                    self.program.make_way = real
                    raise self.program.Stop("it does not run")
                return real(journey, commit, program)
            self.program.make_way = once
            self.fail_()
        with self.at_step(self.of("make_way", self.there), False, broken):
            r = self.update(code=1)
        self.assertIn("it is in v0.1.0 again", r.out)
        self.same(self.everything(), self.before, r.out)

    def test_something_left_to_do_is_a_failure(self):
        with self.at_step(self.of("verify", self.there), False, lambda: os.unlink(self.at(".config/herdr-app/mods/new-mod"))):
            r = self.update(code=1)
        self.assertIn("the installer has something left to do once it has ended", r.out)
        self.same(self.everything(), self.before, r.out)

    def test_ctrl_c_goes_back(self):
        with self.at_step(self.of("install", self.there), False, lambda: os.kill(os.getpid(), signal.SIGINT)):
            r = self.update(code=1)
        self.assertIn("you stopped it", r.out)
        self.same(self.everything(), self.before, r.out)

    def test_choices_that_the_person_changed_meanwhile_are_kept_beside(self):
        self.assertTrue(self.cut(n=self.of("make_way", self.there)))
        self.put(".config/my-herdr/preferences", "module.tests=off\n")
        self.update(answer="b")
        self.assertEqual(self.text(".config/my-herdr/preferences"), CHOICES)
        self.assertEqual(self.text(".config/my-herdr/preferences.before-my-herdr"), "module.tests=off\n")

    def test_a_guard_goes_only_once_the_other_ones_are_in(self):
        """Cut before the installer: the settings have the guards of before, and nobody takes them out. Without their script they
        block, which is what Claude Code does with a hook that ends with 2."""
        self.assertTrue(self.cut(n=self.of("install", self.there)))
        before = self.everything()
        r = subprocess.run([sys.executable, "-I", os.path.join(self.top, "scripts", "install.py"), "--make-way", self.commits["v0.2.0"]], env=self.env,
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stderr, r"settings\.json does not have the guards of that version yet \(new_guard\.py\): the ones there are stay")
        self.same(self.everything(), before)
        self.assertEqual({"old_guard.py", *COMMON} - self.guarded()[0], set())
        old = next(h["command"] for _, _, h in self.program.modules.hooks_of(self.json(".claude/settings.json")) if "old_guard" in h["command"])
        self.assertEqual(subprocess.run(["sh", "-c", old], env=self.env, capture_output=True, timeout=60, stdin=subprocess.DEVNULL).returncode, 2)

    def test_left_as_it_is(self):
        self.assertTrue(self.cut(n=self.of("make_way", self.there)))
        before = self.everything()
        for answer in ("", "y"):
            self.assertIn("left as it is", self.update(answer=answer, code=1).out)
        self.assertIn("a person has to run it", self.update(terminal=False, code=1).out)
        self.same(self.everything(), before)

    def test_what_replaced_a_thing_of_theirs_gives_it_back(self):
        """At a terminal an installer asks, and may put ours in the place of a link of theirs."""
        self.link_ = self.at(".local/bin/new-command")
        os.unlink(self.link_)
        os.symlink("mine", self.link_)
        before = self.everything()
        real = subprocess.run

        def with_yes(argv, **how):      # the installer of the new version, as if the person had said yes to it
            if argv[0] == "sh" and argv[1].endswith("link.sh"):
                code = ("import sys, runpy; sys.path.insert(0, sys.argv[1]); import modules; modules.at_terminal = lambda: True; "
                        "sys.stdin = __import__('io').StringIO('y\\n'); sys.argv = ['install.py']; runpy.run_path(sys.path[0] + '/install.py', run_name='__main__')")
                argv = [sys.executable, "-c", code, os.path.join(self.top, "scripts")]
            return real(argv, **how)
        with mock.patch.object(subprocess, "run", with_yes):
            self.update()
        self.assertEqual(os.readlink(self.link_), os.path.join(self.top, "scripts", "new-command.sh"))
        self.update("--back")
        self.same(self.everything(), before)


@posix_only("groups and sessions of processes; test_update_windows.py has its own")
class Programs(unittest.TestCase):
    def setUp(self):
        self.temp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(rmtree, self.temp)
        self.program = _checkout.load(_checkout.REPO, _home.home_env(self.temp)).update

    def test_one_that_has_ended_can_be_ended(self):
        """Ctrl+C while git runs: it may end by itself before it is stopped, and what is told is the key."""
        p = subprocess.Popen(["true"], **self.program.APART)
        p.wait(timeout=20)
        self.program.end(p)

    def test_a_git_that_takes_too_long_is_not_waited_for(self):
        """Neither what it started in a session of its own, which has its pipes open."""
        start = time.monotonic()
        with self.assertRaisesRegex(self.program.GitFailed, "timed out"):
            self.program.git("-c", "alias.slow=!setsid sleep 60 & sleep 60", "slow", top=self.temp, timeout=1)
        self.assertLess(time.monotonic() - start, 40)


class Terminal(Case):
    def test_a_person_at_a_real_terminal(self):
        env = {**self.env, "CLAUDECODE": "1"}
        argv = [sys.executable, "-I", os.path.join(self.top, "scripts", "update.py")]
        r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("a person has to run it", r.stderr)
        self.assertEqual(on_a_pty(argv, env, lambda _: "y", ask=rb"Go on\? \[y/N\] $")[0], 1)     # an agent's, though it is a terminal
        code, text = on_a_pty(argv, self.env, lambda _: "y", ask=rb"Go on\? \[y/N\] $")
        self.assertEqual(code, 0, text)
        self.assertIn("my-herdr is in v0.2.0. To go back to v0.1.0: my-update --back", text)
        self.guarded()

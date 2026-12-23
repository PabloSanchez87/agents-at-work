"""Tests of scripts/link.ps1 (native Windows), the program around scripts/install.py: what that one does is in
test_install_windows.py.

Static checks always run. On native Windows, and on WSL with powershell.exe (Windows PowerShell 5.1, the oldest one
supported) and, if present, pwsh.exe (PowerShell 7), link.ps1 really runs on a copy of the repo in a Windows temp
folder, with USERPROFILE, HOME and HERDR_APP_HOME inside it: the real profile is never touched.
"""
import base64, json, os, re, shutil, subprocess, sys, tempfile, unittest
from _home import home_env
from _platform import rmtree
from _marks import slow

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import modules  # noqa: E402

NATIVE = os.name == "nt"
if NATIVE:
    import _winapi
PS1 = os.path.join(REPO, "scripts", "link.ps1")
# The commands that must work from PowerShell (a .cmd next to each sh launcher).
REQUIRED = {"fric", "spawn-child", "my-issue", "my-retro", "my-queue", "my-env", "my-grant",
            "my-version", "herdr-window", "my-claude", "my-name", "my-orchestrator", "my-unlink", "my-update", "my-web"}
PY_LAUNCHERS = {"my-retro", "my-queue", "my-env", "my-grant", "my-orchestrator", "my-update", "my-web"}
ENTRY = {"name": "Claude Code (personal)", "icon": "icons/claude.svg", "run": ["my-claude", "personal"]}


def read(path):
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


class TestStatic(unittest.TestCase):
    def setUp(self):
        self.t = read(PS1)

    def test_bom_and_crlf(self):
        with open(PS1, "rb") as f:
            raw = f.read()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "PowerShell 5.1 reads a .ps1 without BOM as ANSI")
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), "mixed line endings (.gitattributes: *.ps1 eol=crlf)")

    def test_every_required_command_has_a_launcher(self):
        # The list is scripts/modules.tsv's; a .py runs with Python, anything else with sh.
        got = {r.name: r.source for r in modules.here(modules.load(), windows=True) if r.kind == "command"}
        self.assertEqual(set(got), REQUIRED | {"my-herdr-render"})     # my-try is for Linux/WSL only
        self.assertEqual({n for n, src in got.items() if src.endswith(".py")}, PY_LAUNCHERS)

    def test_never_the_bash_of_wsl(self):
        self.assertIn('$p -notlike "*\\System32\\*"', self.t)

    def test_no_chcp_and_machine_name(self):
        # No launcher changes the console code page: chcp 65001 does not fix a captured $o = & my-name ... in
        # PowerShell 5.1 (it decodes with the code page it cached at start) and it stays in the caller's console,
        # garbling later captures. my_name.py prints ASCII separators when captured, and
        # Python writes to a console through the Unicode API.
        self.assertNotIn("chcp", self.t + read(os.path.join(REPO, "scripts", "install.py")))
        # This machine's name: asked only when interactive, never overwritten.
        self.assertIn('$machineNameFile = Join-Path $myConfig "machine-name"', self.t)
        self.assertIn("if (-not (Test-Path -LiteralPath $machineNameFile) -and -not $machinesOff)", self.t)
        self.assertIn("-not [Console]::IsInputRedirected", self.t)
        # Read-Host throws under powershell -NonInteractive; with $ErrorActionPreference = "Stop" that would end
        # link.ps1 before the app's folder: the prompt is inside a try/catch.
        block = self.t[self.t.index("$machineNameFile = Join-Path"):self.t.index("# Git Bash reads ~ as HOME")]
        self.assertLess(block.index("try {"), block.index("Read-Host '"))
        self.assertIn("} catch {", block[block.index("Read-Host '"):])
        # The warning gives a command that writes it as one ASCII word (echo > writes UTF-16 in PowerShell 5.1).
        self.assertIn("Set-Content -Encoding ascii -Path '$machineNameFile' -Value <name>", self.t)

    def test_the_question_for_the_name_is_the_one_of_link_sh(self):
        asked = re.search(r"Read-Host '([^']*)'", self.t)[1]
        self.assertIn(f"printf '{asked}: '", read(os.path.join(REPO, "scripts", "link.sh")))

    def test_the_installer_has_the_terminal(self):
        # Not captured nor piped: the questions need the person's terminal.
        self.assertIn('\n    & $py -I (Join-Path $repo "scripts\\install.py") @args\n', self.t)


def windows_shells():
    if NATIVE:
        return [s for s in ("powershell.exe", "pwsh.exe") if shutil.which(s)]
    try:
        with open("/proc/version") as f:
            if "microsoft" not in f.read().lower():
                return []
    except OSError:
        return []
    return [s for s in ("powershell.exe", "pwsh.exe") if shutil.which(s)]


def windows_temp():
    if NATIVE:
        return os.path.realpath(tempfile.gettempdir())
    try:
        out = subprocess.run(["cmd.exe", "/d", "/c", "echo %TEMP%"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                             cwd="/mnt/c").stdout.strip()
        return subprocess.run(["wslpath", "-u", out], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def winpath(p):
    if NATIVE:
        return os.path.normpath(p)
    return subprocess.run(["wslpath", "-w", p], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=60).stdout.strip()


def quoted(p):
    """The same, to go between single quotes in PowerShell."""
    return winpath(p).replace("'", "''")


def remove(p):
    """Removes a Windows folder without following its junctions (they point into the repo copy)."""
    subprocess.run(["cmd.exe", "/d", "/c", "rmdir", "/s", "/q", winpath(p)], capture_output=True,
                   cwd=None if NATIVE else "/mnt/c", timeout=120)


@unittest.skipUnless(windows_shells() and (NATIVE or shutil.which("wslpath")), "needs Windows, or WSL with powershell.exe")
@slow
class TestRun(unittest.TestCase):
    def setUp(self):
        base = windows_temp()
        # Only a real Windows folder: with WSL interop down, cmd.exe prints nothing and wslpath turns "" into
        # ".", which left test folders in the current directory (the repo).
        if not (NATIVE or base.startswith("/mnt/")) or not os.path.isdir(base):
            self.skipTest("no Windows temp folder (WSL interop down?)")
        # A space, a non-ASCII letter and a quote in every path, as in some user folders.
        self.tmp = tempfile.mkdtemp(prefix="my-herdr l'ink ñ-", dir=base)
        self.addCleanup(remove, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        self.app = os.path.join(self.tmp, "app")
        self.bin = os.path.join(self.home, ".local", "bin")
        self.second_file = os.path.join(self.home, ".config", "my-herdr", "second-profile")
        # A small copy of the repo: the real scripts and claude/, empty mods, a fake my-claude.sh.
        shutil.copytree(os.path.join(REPO, "scripts"), os.path.join(self.repo, "scripts"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(os.path.join(REPO, "claude"), os.path.join(self.repo, "claude"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        for d in ("layouts", "config"):
            shutil.copytree(os.path.join(REPO, "herdr", d), os.path.join(self.repo, "herdr", d))
        for r in modules.load():
            if r.kind == "mod":
                write(os.path.join(self.repo, *r.source.split("/"), "mod.json"), "{}\n")
        for path in ("my-viewer/render.sh", "my-commands/commands.json"):
            shutil.copy(os.path.join(REPO, "herdr", "mods", path), os.path.join(self.repo, "herdr", "mods", path))
        write(os.path.join(self.repo, "scripts", "my-claude.sh"), '#!/bin/sh\necho "fake my-claude $*"\n')
        subprocess.run(["git", "init", "-q", self.repo], check=True, timeout=60)
        # A computer from before (its checkout has the notes in it): the second account is called personal.
        write(os.path.join(self.repo, "feedback", "work", "a.md"), "x\n")
        subprocess.run(["git", "-C", self.repo, "add", "feedback"], check=True, timeout=60)
        # No local pull.rebase (Git for Windows' installer sets pull.rebase=false system-wide: that must not
        # count); a local rebase.autoStash of the user's own: kept.
        subprocess.run(["git", "-C", self.repo, "config", "rebase.autoStash", "false"], check=True, timeout=60)
        os.makedirs(self.home)
        self.reset_programs()

    def reset_programs(self):
        write(os.path.join(self.app, "programs.json"),
              json.dumps({"programs": {"lazygit": {"name": "Git", "tile": "#f05032"}}, "shells": ["xonsh"]}))

    def ps(self, shell, body):
        """Runs body in a PowerShell with the fake profile; returns (code, output on one line)."""
        script = os.path.join(self.tmp, "run.ps1")
        w = {k: quoted(v) for k, v in (("home", self.home), ("app", self.app), ("repo", self.repo))}
        write(script, "﻿" + (
            f"$env:USERPROFILE = '{w['home']}'; $env:HOME = '{w['home']}'; $env:HERDR_APP_HOME = '{w['app']}'\r\n"
            "Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue\r\n"
            "Remove-Item Env:CODEX_HOME -ErrorAction SilentlyContinue\r\n"
            "Remove-Item Env:XDG_* -ErrorAction SilentlyContinue\r\n"
            f"{body.replace('$REPO', w['repo']).replace('$BIN', quoted(self.bin))}\r\nexit $LASTEXITCODE\r\n"))
        r = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", winpath(script)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, cwd=self.tmp,
                           stdin=subprocess.DEVNULL, env=home_env(self.home) if NATIVE else None)
        # The console wraps long warnings: whitespace collapsed, so messages are found whole.
        return r.returncode, " ".join((r.stdout + r.stderr).split())

    def link(self, shell, before=""):
        code, out = self.ps(shell, before + "& '$REPO\\scripts\\link.ps1'")
        self.assertEqual(code, 0, out)
        return out

    def programs(self):
        with open(os.path.join(self.app, "programs.json"), encoding="utf-8-sig") as f:
            return json.load(f)

    def git(self, key):
        return subprocess.run(["git", "-C", self.repo, "config", "--local", "--get", key],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout.strip()

    def test_link(self):
        for shell in windows_shells():
            with self.subTest(shell=shell):
                self.run_scenario(shell)

    def run_scenario(self, shell):
        write(self.second_file, "~/.claude-personal\n")
        write(os.path.join(self.home, ".codex", "AGENTS.md"), "mine\n")   # Codex installed: my-tests + its rule
        out = self.link(shell)
        has_bash = "Git Bash (Git for Windows' bin\\bash.exe) not found" not in out
        self.assertTrue(os.path.exists(os.path.join(self.app, "mods", "my-files", "mod.json")), out)
        # Launchers: one sh script and one .cmd per command; none for the Linux/WSL-only ones.
        for n in REQUIRED:
            self.assertIn("my-herdr launcher", read(os.path.join(self.bin, n)), n)
            if n in PY_LAUNCHERS:   # -I ignores PYTHONUTF8: without -X utf8 emoji die on cp1252
                self.assertIn(" -X utf8 -I ", read(os.path.join(self.bin, n)), n)
            if has_bash:
                self.assertIn(f'"%~dp0{n}" %*', read(os.path.join(self.bin, n + ".cmd")), n)
        if has_bash:
            self.assertNotIn("chcp", read(os.path.join(self.bin, "my-name.cmd")))
        self.assertIn("machine-name", out)   # not interactive: a warning, no file written
        self.assertFalse(os.path.exists(os.path.join(self.home, ".config", "my-herdr", "machine-name")))
        for n in ("my-try", "my-try.cmd"):
            self.assertFalse(os.path.exists(os.path.join(self.bin, n)), n)
        # Both profiles: hooks, skills and the CLAUDE.md block.
        for p in (".claude", ".claude-personal"):
            settings = read(os.path.join(self.home, p, "settings.json"))
            self.assertIn("secrets_guard.py", settings, p)
            self.assertIn("publish_gate.py", settings, p)
            self.assertTrue(os.path.exists(os.path.join(self.home, p, "skills", "herdr", "SKILL.md")), p)
            self.assertIn("<!-- my-herdr:start", read(os.path.join(self.home, p, "CLAUDE.md")), p)
        # Codex: only the skills that are not about Claude Code.
        self.assertTrue(os.path.exists(os.path.join(self.home, ".codex", "skills", "my-tests", "SKILL.md")), out)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".codex", "skills", "herdr")), out)
        agents = read(os.path.join(self.home, ".codex", "AGENTS.md"))
        self.assertTrue(agents.startswith("mine\n"), agents)
        self.assertIn("<!-- my-herdr:start", agents); self.assertIn("my-tests", agents)
        # The + menu entry, merged with what was there.
        progs = self.programs()
        if has_bash:
            self.assertEqual(progs["programs"]["claude-personal"], ENTRY)
        self.assertEqual(progs["programs"]["lazygit"], {"name": "Git", "tile": "#f05032"})
        self.assertEqual(progs["shells"], ["xonsh"])
        # git config: set where the repo had no value, the user's own value kept.
        self.assertEqual(self.git("pull.rebase"), "true")
        self.assertEqual(self.git("rebase.autoStash"), "false")

        # Idempotent: a second run writes nothing.
        before = self.programs()
        out = self.link(shell)
        self.assertNotIn("my-herdr changes", out)
        self.assertEqual(self.programs(), before)

        if has_bash:
            # The .cmd launchers work from PowerShell, exit code included, also found by name on the PATH.
            code, text = self.ps(shell, "& '$BIN\\my-env.cmd' --help")
            self.assertEqual(code, 0, text)
            self.assertIn("my-env", text)
            code, text = self.ps(shell, "& '$BIN\\my-env.cmd' no-such-subcommand")
            self.assertNotEqual(code, 0, text)
            code, text = self.ps(shell, "$env:Path = '$BIN;' + $env:Path; my-claude personal")
            self.assertEqual(code, 0, text)
            self.assertIn("fake my-claude personal", text)

        # No second profile any more: our entry goes, the others stay, and the file does not come back by itself.
        os.remove(self.second_file)
        out = self.link(shell)
        if has_bash:
            self.assertIn("my-herdr changes", out)
        self.assertFalse(os.path.exists(self.second_file))
        progs = self.programs()
        self.assertNotIn("claude-personal", progs["programs"])
        self.assertIn("lazygit", progs["programs"])

        # An entry of that name changed by hand is never touched.
        progs["programs"]["claude-personal"] = {"name": "Mine", "run": ["my-claude.cmd", "personal"]}
        write(os.path.join(self.app, "programs.json"), json.dumps(progs))
        self.link(shell)
        self.assertEqual(self.programs()["programs"]["claude-personal"]["name"], "Mine")
        write(self.second_file, "~/.claude-personal\n")
        self.link(shell)
        self.assertEqual(self.programs()["programs"]["claude-personal"]["name"], "Mine")
        # Reset for the next shell.
        remove(self.home); os.makedirs(self.home)
        self.reset_programs()

    def test_a_file_that_herdr_has_open_stops_it_whole(self):
        keys = os.path.join(self.app, "keys.json")
        write(keys, '{"mine": true}\n')
        before = self.tree()
        for shell in windows_shells():
            code, out = self.ps(shell, f"$h = [IO.File]::Open('{quoted(keys)}', 'Open', 'Read', 'None'); "
                                       "try { & '$REPO\\scripts\\link.ps1' } finally { $h.Close() }")
            self.assertEqual((code, self.tree()), (1, before), out)
            self.assertIn(f"another program has it open: {winpath(keys)}. Close that program and run the installer again", out)
            self.assertIn("nothing was changed", out)

    def test_options_and_what_it_leaves_in_the_session(self):
        """Its errors do not stop a caller that captures them, and the variables are as they were, also if it fails."""
        before = self.tree()
        for shell in windows_shells():
            shown = "; \"code=$LASTEXITCODE python=[$env:MY_HERDR_PYTHON] bash=[$env:CLAUDE_CODE_GIT_BASH_PATH]\"; exit 0"
            preset = "$ErrorActionPreference = 'Stop'; $env:MY_HERDR_PYTHON = 'mine'; Remove-Item Env:CLAUDE_CODE_GIT_BASH_PATH -ErrorAction SilentlyContinue; "
            _, out = self.ps(shell, preset + "$o = & '$REPO\\scripts\\link.ps1' --dry-run 2>&1; \"$o\"" + shown)
            self.assertIn("my-herdr changes", out)
            self.assertIn("code=0 python=[mine] bash=[]", out)
            self.assertNotIn("machine-name", out)
            _, out = self.ps(shell, preset + "& '$REPO\\scripts\\link.ps1' --wrong" + shown)
            self.assertIn("unknown option: --wrong", out)
            self.assertIn("code=2 python=[mine] bash=[]", out)
            self.assertEqual(self.tree(), before)
        write(os.path.join(self.home, ".claude", "settings.json"), "{not json")
        before = self.tree()
        for shell in windows_shells():
            _, out = self.ps(shell, preset + "$o = & '$REPO\\scripts\\link.ps1' 2>&1; \"$o\"" + shown)
            self.assertIn("code=1 python=[mine] bash=[]", out)
            self.assertEqual(self.tree(), before)

    def test_my_unlink(self):
        """By its name, from PowerShell: it removes its own launcher and .cmd, and that is not an error."""
        for shell in windows_shells():
            out = self.link(shell)
            if "Git Bash (Git for Windows' bin\\bash.exe) not found" in out:
                self.skipTest("no Git Bash on this Windows")
            path = "$env:Path = '$BIN;' + $env:Path; "
            code, out = self.ps(shell, path + "my-unlink --dry-run --force")
            self.assertEqual(code, 0, out)
            self.assertIn("my-herdr changes", out)
            code, out = self.ps(shell, path + "my-env --help")      # one in Python, from this folder with a quote
            self.assertEqual(code, 0, out)
            before = self.tree()
            code, out = self.ps(shell, path + "my-unlink")      # nobody types the code: the guards would be lost
            self.assertEqual((code, self.tree()), (1, before), out)
            self.assertIn("my-unlink --force", out)
            write(os.path.join(self.home, ".claude", "settings.json"), "{}\n")        # the person took them out by hand
            code, out = self.ps(shell, path + "my-unlink")
            self.assertEqual(code, 0, out)
            self.assertNotIn("is not the main checkout", out)
            self.assertNotIn("batch", out)
            self.assertNotIn("Windows app folder", out)
            self.assertEqual([p for p in self.tree() if p.startswith((self.bin, self.app)) and not p.endswith(("programs.json", "settings.json"))], [], out)
            self.reset_programs()

    def fakes(self, **commands):
        """What goes before the body: py, python and python3 are these .cmd, before the real ones of the PATH."""
        for name in ("py", "python", "python3"):
            write(os.path.join(self.tmp, "fakes", name + ".cmd"), f"@{commands.get(name, 'exit /b 1')}\r\n")
        return f"$env:Path = '{quoted(os.path.join(self.tmp, 'fakes'))};' + $env:Path; "

    @unittest.skipUnless(NATIVE, "the PATH, the Python and the Git of native Windows")
    def test_what_it_says_around_the_installer(self):
        git, real = os.path.join(self.tmp, "Git"), os.path.join(os.environ["ProgramFiles"], "Git")
        if not os.path.isfile(os.path.join(real, "bin", "bash.exe")):
            self.skipTest("no Git Bash in its usual folder")
        import _winapi
        _winapi.CreateJunction(real, git)       # on nobody's PATH
        self.addCleanup(os.rmdir, git)
        write(self.second_file, "~/.claude-two\n")
        write(os.path.join(self.home, ".claude-two", "skills", "only-here", "SKILL.md"), "x\n")
        out = self.link(windows_shells()[0], f"$env:HOME = 'C:\\elsewhere'; $env:CLAUDE_CODE_GIT_BASH_PATH = '{quoted(git)}\\bin\\bash.exe'; ")
        self.assertRegex(out, r"l'ink [^\\]*\\Git\\bin is not on your PATH")        # not the accent: it is in the console's code page
        self.assertRegex(out, r"home\\\.local\\bin is not on your PATH")
        self.assertIn("HOME is set to C:\\elsewhere, not your USERPROFILE", out)
        self.assertIn("only-here", out)

    @unittest.skipUnless(NATIVE, "the PATH, the Python and the Git of native Windows")
    def test_the_python_and_the_git_that_it_needs(self):
        shell, run, before = windows_shells()[0], "& '$REPO\\scripts\\link.ps1' --dry-run", self.tree()
        old = f'"{sys.executable}" -c "import sys; sys.version_info = (3, 8, 9); exec(sys.argv[1])" %'
        code, out = self.ps(shell, self.fakes(py=old + "3", python=old + "2", python3=old + "2") + run)
        self.assertEqual(code, 1, out)
        self.assertIn("No Python 3.9 or newer", out)
        venv = os.path.join(self.tmp, "niño")
        subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", venv], check=True, timeout=120, stdin=subprocess.DEVNULL)
        accent = "$env:N = [string][char]241; "     # a .cmd has no other way to write it that every code page reads
        code, out = self.ps(shell, accent + self.fakes(python='"%~dp0..\\ni%N%o\\Scripts\\python.exe" %*') + run)
        self.assertEqual(code, 0, out)
        self.assertIn("my-herdr changes", out)
        code, out = self.ps(shell, f"$env:Path = \"$env:SystemRoot\\System32;{os.path.dirname(sys.executable)}\"; " + run)
        self.assertEqual(code, 1, out)
        self.assertIn("Install Git for Windows", out)
        self.assertEqual(self.tree(), before)

    @unittest.skipUnless(NATIVE, "the PATH and the Python of native Windows")
    def test_the_folder_of_the_store_has_real_ones_too(self):
        """Python's own install manager puts its py where the fake ones of the Store are: what they answer tells them apart."""
        store, asked = os.path.join(self.tmp, "WindowsApps"), os.path.join(self.tmp, "asked")
        fake = '@echo [%*]>>"%~dp0..\\asked"\r\n@echo Python was not found; run without arguments to install from the Microsoft Store.\r\n@exit /b 9009'
        # The manager installs a Python by itself if there is none, unless this variable says no.
        real = f'@if not "%PYTHON_MANAGER_AUTOMATIC_INSTALL%"=="false" exit /b 1\r\n@"{sys.executable}" '
        write(os.path.join(store, "installed", "python.exe"), "")
        of_the_store = base64.b64encode(os.path.join(store, "installed", "python.exe").encode("utf-16-le")).decode()
        path = os.pathsep.join([store, os.path.join(os.environ["SystemRoot"], "System32"), os.path.dirname(shutil.which("git"))])
        for case, commands, code in (
                ("the manager's", {"py": real + "%2 %3"}, 0),
                ("the fake ones", {}, 1),
                ("the one of the Store, installed", {"py": "@echo " + of_the_store}, 1),
                ("one that never ends", {"py": '@ping -n 100 127.0.0.1 >nul', "python3": real + "%*"}, 0)):
            with self.subTest(case):
                for name in ("py", "python", "python3"):
                    write(os.path.join(store, name + ".cmd"), commands.get(name, fake) + "\r\n")
                write(asked, "")
                got, out = self.ps(windows_shells()[0], f"$env:Path = '{quoted(path)}'; & '$REPO\\scripts\\link.ps1' --dry-run")
                self.assertEqual(got, code, out)
                self.assertIn("No Python 3.9 or newer" if code else "my-herdr changes", out)
                self.assertNotIn("[]", read(asked))     # without arguments the real fake one opens the Store

    def test_a_git_in_another_folder(self):
        """A terminal of Git Bash, and my-update, have its mingw64\\bin first in the PATH, and not its cmd."""
        if not NATIVE:
            self.skipTest("Git for native Windows")
        git = os.path.dirname(os.path.dirname(shutil.which("git")))
        git = os.path.dirname(git) if os.path.basename(git).lower().startswith(("mingw", "ucrt")) else git
        _winapi.CreateJunction(git, os.path.join(self.tmp, "Another Git"))
        inside = next(x for x in ("ucrt64", "mingw64") if os.path.isfile(os.path.join(git, x, "bin", "git.exe")))      # ucrt64 since Git 2.56
        for folder in ("cmd", inside + "\\bin"):
            path = os.pathsep.join([os.path.join(self.tmp, "Another Git", folder), os.path.dirname(sys.executable), os.path.join(os.environ["SystemRoot"], "System32")])
            code, out = self.ps(windows_shells()[0], f"$env:Path = '{quoted(path)}'; $env:CLAUDE_CODE_GIT_BASH_PATH = ''; $env:ProgramFiles = 'C:\\none'; "
                                "& '$REPO\\scripts\\link.ps1' --dry-run")
            with self.subTest(folder):
                self.assertEqual(code, 0, out)
                self.assertNotIn("not found", out)
                self.assertIn("fric.cmd", out)

    def test_another_git_without_git_bash_changes_nothing(self):
        if not NATIVE:
            self.skipTest("Git for native Windows")
        os.makedirs(os.path.join(self.tmp, "other-git"))
        shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "where.exe"), os.path.join(self.tmp, "other-git", "git.exe"))
        path = os.pathsep.join([os.path.join(self.tmp, "other-git"), os.path.dirname(sys.executable), os.path.join(os.environ["SystemRoot"], "System32")])
        before = self.tree()
        code, out = self.ps(windows_shells()[0], f"$env:Path = '{quoted(path)}'; $env:CLAUDE_CODE_GIT_BASH_PATH = ''; $env:ProgramFiles = 'C:\\none'; "
                            "$env:LOCALAPPDATA = 'C:\\none'; & '$REPO\\scripts\\link.ps1'")
        self.assertEqual(code, 1, out)
        self.assertIn("not found, so nothing was changed", out)
        self.assertEqual(self.tree(), before)

    def test_unlink_sh_without_its_launcher(self):
        """The variable with the Python is the launcher's: without it, py -3 and not the python3 of the Store."""
        if not NATIVE:
            self.skipTest("Git Bash of native Windows")
        self.link(windows_shells()[0])
        code, out = self.ps(windows_shells()[0], "$env:MY_HERDR_PYTHON = ''; sh '$REPO/scripts/unlink.sh' --dry-run --force")
        self.assertEqual(code, 0, out)
        self.assertIn("my-herdr changes", out)

    def choose(self, *lines):
        write(os.path.join(self.home, ".config", "my-herdr", "preferences"), "".join(x + "\n" for x in lines))

    def tree(self):
        """Every file and junction under the home and the app folder, without AppData (PowerShell makes its own there)
        and .cache (the installer's lock stays)."""
        every = (os.path.join(d, n) for top in (self.home, self.app) for d, dirs, names in os.walk(top) for n in dirs + names)
        return sorted(p for p in every if not p.startswith((os.path.join(self.home, "AppData"), os.path.join(self.home, ".cache"))))

    def test_a_module_that_is_off_loses_what_points_to_this_checkout(self):
        sh = "powershell.exe"
        os.makedirs(os.path.join(self.home, ".codex"))
        out = self.link(sh)
        skills, mods, codex = (os.path.join(self.home, ".claude", "skills"), os.path.join(self.app, "mods"),
                               os.path.join(self.home, ".codex"))
        everything = [set(os.listdir(d)) for d in (self.bin, skills, mods)]
        self.assertTrue(os.path.exists(os.path.join(codex, "skills", "my-tests", "SKILL.md")), out)
        write(os.path.join(self.bin, "my-version"), "#!/bin/sh\necho mine\n")      # not ours to remove
        self.choose("module.machines=off", "module.versions=off", "module.codex=off", "module.guards=off")
        out = self.link(sh)
        self.assertNotIn("machine-name", out)       # no other machine to agree with
        gone = [a - set(os.listdir(d)) for a, d in zip(everything, (self.bin, skills, mods))]
        self.assertEqual(gone[0] - {n + ".cmd" for n in gone[0]}, {"my-orchestrator", "my-web"}, out)
        self.assertEqual({n for n in gone[0] if n.endswith(".cmd")} <= {"my-orchestrator.cmd", "my-web.cmd"}, True, gone)
        self.assertEqual(gone[1:], [{"herdr-machines", "herdr-codex", "my-version"}, {"my-peers"}], out)
        self.assertEqual(read(os.path.join(self.bin, "my-version")), "#!/bin/sh\necho mine\n")
        self.assertFalse(os.path.lexists(os.path.join(codex, "skills", "my-tests")), out)
        self.assertNotIn("my-tests", read(os.path.join(codex, "AGENTS.md")))
        self.assertTrue(os.path.exists(os.path.join(self.repo, "claude", "skills", "my-tests", "SKILL.md")))   # the target stays
        self.assertNotIn(read(os.path.join(REPO, "claude", "global", "60-machines.md")).strip(),
                         read(os.path.join(self.home, ".claude", "CLAUDE.md")))
        # Nobody at a terminal: the guards stay.
        self.assertIn("the guards stay", out)
        self.assertIn("secrets_guard.py", read(os.path.join(self.home, ".claude", "settings.json")))
        self.assertTrue(os.path.exists(os.path.join(self.bin, "my-grant")), out)

    def test_it_changes_nothing_when_it_stops(self):
        sh = "powershell.exe"
        write(os.path.join(self.home, ".claude", "settings.json"), "{not json")
        before = self.tree()
        code, out = self.ps(sh, "& '$REPO\\scripts\\link.ps1'")
        self.assertEqual((code, sorted(set(self.tree()) ^ set(before))), (1, []), out)
        self.assertIn("nothing was changed", out)
        # No Python 3.9.
        code, out = self.ps(sh, "$env:Path = \"$env:SystemRoot\\System32\"; & '$REPO\\scripts\\link.ps1'")
        self.assertEqual((code, self.tree()), (1, before), out)
        self.assertIn("No Python 3", out)
        # A linked git worktree, and a home that is not a test's temporary one.
        remove(os.path.join(self.repo, ".git"))
        write(os.path.join(self.repo, ".git"), "gitdir: C:/x/main/.git/worktrees/wt\n")
        elsewhere = os.path.join(self.tmp, "tmp")
        os.makedirs(elsewhere)
        code, out = self.ps(sh, f"$env:TEMP = $env:TMP = '{quoted(elsewhere)}'; & '$REPO\\scripts\\link.ps1'")
        self.assertEqual((code, self.tree()), (1, before), out)
        self.assertIn("is a git worktree", out)

    def test_profiles_with_claude_config_dir_as_link_sh(self):
        """As link.sh: the current profile and, with a second account, ~/.claude (if it exists) and the
        second one; a CLAUDE_CONFIG_DIR that is neither no longer leaves ~/.claude out."""
        sh = "powershell.exe"
        if not shutil.which(sh):
            self.skipTest("no powershell.exe")
        third = os.path.join(self.home, "third profile")
        before = f"$env:CLAUDE_CONFIG_DIR = '{quoted(third)}'; "
        os.makedirs(os.path.join(self.home, ".claude"))
        out = self.link(sh, before)   # single account: only the current profile
        self.assertIn("secrets_guard.py", read(os.path.join(third, "settings.json")), out)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "settings.json")), out)
        write(self.second_file, "~/.claude-personal\n")
        out = self.link(sh, before)
        for p in (third, os.path.join(self.home, ".claude"), os.path.join(self.home, ".claude-personal")):
            self.assertIn("secrets_guard.py", read(os.path.join(p, "settings.json")), p)

    def test_edge_cases(self):
        """Windows PowerShell 5.1 only: the one whose defaults (ANSI, UTF-16) cause trouble."""
        sh = "powershell.exe"
        if not shutil.which(sh):
            self.skipTest("no powershell.exe")
        out = self.link(sh)
        if "Git Bash (Git for Windows' bin\\bash.exe) not found" in out:
            self.skipTest("no Git Bash on this Windows")

        # Second profile: a path pasted with quotes ("Copy as path"), an accent, UTF-8 with BOM
        # (what Set-Content -Encoding UTF8 writes in 5.1).
        second = os.path.join(self.home, "José personal")
        os.makedirs(os.path.dirname(self.second_file), exist_ok=True)
        with open(self.second_file, "wb") as f:
            f.write(b"\xef\xbb\xbf" + f'"{winpath(self.home)}\\José personal"\r\n'.encode("utf-8"))
        out = self.link(sh)
        self.assertIn("secrets_guard.py", read(os.path.join(second, "settings.json")), out)
        self.assertEqual(self.programs()["programs"]["claude-personal"], ENTRY)

        # Run from a session of the second account (CLAUDE_CONFIG_DIR = that profile): ~/.claude is still
        # the default one and the menu entry stays.
        os.remove(os.path.join(self.home, ".claude", "settings.json"))
        out = self.link(sh, f"$env:CLAUDE_CONFIG_DIR = '{quoted(second)}'; ")
        self.assertNotIn("ignoring it", out)
        self.assertIn("secrets_guard.py", read(os.path.join(self.home, ".claude", "settings.json")), out)
        self.assertEqual(self.programs()["programs"]["claude-personal"], ENTRY)

        # ANSI (5.1's Set-Content default) and UTF-16 (5.1's >): not UTF-8 → warned, no second profile,
        # so our entry goes.
        for raw in (f"{winpath(self.home)}\\José personal\r\n".encode("cp1252"),
                    f"{winpath(self.home)}\\x\r\n".encode("utf-16")):
            with open(self.second_file, "wb") as f:
                f.write(raw)
            out = self.link(sh)
            self.assertIn("is not UTF-8", out)
            self.assertNotIn("claude-personal", self.programs()["programs"])
        os.remove(self.second_file)

        # Without the my-claude command, no menu entry even with a second profile.
        write(self.second_file, "~/.claude-personal\n")
        self.choose("module.accounts=off")
        out = self.link(sh)
        self.assertFalse(os.path.exists(os.path.join(self.bin, "my-claude")), out)
        self.assertNotIn("claude-personal", self.programs()["programs"])

        # A launcher of the user's own: left alone, and no .cmd wrapping it.
        os.remove(os.path.join(self.bin, "fric")); os.remove(os.path.join(self.bin, "fric.cmd"))
        write(os.path.join(self.bin, "fric"), "#!/bin/sh\necho mine\n")
        out = self.link(sh)
        self.assertIn("is not a my-herdr launcher", out)
        self.assertEqual(read(os.path.join(self.bin, "fric")), "#!/bin/sh\necho mine\n")
        self.assertFalse(os.path.exists(os.path.join(self.bin, "fric.cmd")))

        # An invalid programs.json is left byte for byte.
        write(os.path.join(self.app, "programs.json"), '{"programs": {bad')
        os.remove(self.second_file)
        out = self.link(sh)
        self.assertIn("could not be read as JSON", out)
        self.assertEqual(read(os.path.join(self.app, "programs.json")), '{"programs": {bad')


if __name__ == "__main__":
    unittest.main()

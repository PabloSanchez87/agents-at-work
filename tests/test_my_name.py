"""Naming rules of scripts/my_name.py (my-name) and the shared vectors in tests/fixtures/session-names.json."""
import json, os, sys, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import my_name  # noqa: E402

VECTORS = os.path.join(REPO, "tests", "fixtures", "session-names.json")


class Rules(unittest.TestCase):
    def test_valid(self):
        for n in ["conexion", "issue-125", "a", "x" * 32, "9lives", "spec_v2.1", "tab"]:
            self.assertTrue(my_name.valid(n), n)
        for n in ["", "-x", ".x", "X", "con espacio", "x" * 33, "t5", "t8f", "t10s", "t4k", "ñ"]:
            self.assertFalse(my_name.valid(n), n)

    def test_slug(self):
        self.assertEqual(my_name.slug("Conexión BD"), "conexion-bd")
        self.assertEqual(my_name.slug("  --Spec: identidad!! "), "spec-identidad")
        self.assertEqual(my_name.slug("x" * 40), "x" * 32)
        self.assertEqual(my_name.slug("t5"), "")
        self.assertEqual(my_name.slug("¡!"), "")

    def test_unique(self):
        self.assertEqual(my_name.unique("a", set()), "a")
        self.assertEqual(my_name.unique("a", {"a"}), "a-2")
        self.assertEqual(my_name.unique("a", {"a", "a-2"}), "a-3")
        self.assertEqual(my_name.unique("x" * 32, {"x" * 32}), "x" * 30 + "-2")

    def test_user_name(self):
        self.assertEqual(my_name.user_name("  Conexión BD \n otra"), "Conexión BD")
        self.assertEqual(len(my_name.user_name("y" * 50)), 32)

    def test_visible(self):
        self.assertEqual(my_name.visible("desktop", "conexion"), "desktop · conexion")
        self.assertEqual(my_name.visible("laptop", "reviewer", "conexion"), "laptop · reviewer ← conexion")

    def test_vectors(self):
        with open(VECTORS, encoding="utf-8") as f:
            for v in json.load(f):
                self.assertEqual(my_name.resolve(v["t"]), v["name"], v["why"])


import io, shutil, subprocess, tempfile
from unittest import mock
from _home import home_env
from _platform import SH, executable, posix_only, rmtree

TERMS = {
    "t1": {"address": "t1", "name": None, "title": "✳ session-ordenador", "labels": {}, "parent": None, "state": "live"},
    "t2": {"address": "t2", "name": "reviewer", "title": "", "labels": {}, "parent": "t1", "state": "live"},
    "t3": {"address": "t3", "name": None, "title": "", "labels": {"my.name": "mine", "my.name-owner": "user"}, "parent": None, "state": "live"},
    "laptop/t37": {"address": "laptop/t37", "name": None, "title": "", "labels": {"my.name": "conexion"}, "parent": None, "state": "live"},
}
LS = {"terminals": [{"address": a, "name": t["name"], "agent": "claude-code", "state": "live", "status": "idle"} for a, t in TERMS.items()]}
MACHINES = {"machines": [{"name": "laptop", "host": "lapt-x", "target": "laptop", "state": "connected"}]}


def fake_hc(*args):
    if args[0] == "get":
        return TERMS.get(args[1])
    if args[0] == "ls" and "--label" in args:
        k, v = args[args.index("--label") + 1].split("=", 1)
        return {"terminals": [{"address": a} for a, t in TERMS.items() if t["labels"].get(k) == v]}
    if args[0] == "ls":
        return LS
    if args[:2] == ("machine", "ls"):
        return MACHINES
    return None


class Cli(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(my_name, "hc_json", side_effect=fake_hc)
        p.start(); self.addCleanup(p.stop)
        self.home = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.home)
        self.conf = os.path.join(self.home, ".config", "my-herdr")
        os.makedirs(self.conf)
        with open(os.path.join(self.conf, "machine-name"), "w") as f:
            f.write("desktop\n")
        env = home_env(self.home)
        env.pop("HC_TERMINAL_ID", None)   # the real session's terminal: each test sets its own
        e = mock.patch.dict(os.environ, env, clear=True)
        e.start(); self.addCleanup(e.stop)

    def test_own_machine_file_then_fric(self):
        self.assertEqual(my_name.own_machine(), "desktop")
        os.remove(os.path.join(self.conf, "machine-name"))
        with open(os.path.join(self.conf, "machine"), "w") as f:
            f.write("personal\n")
        self.assertEqual(my_name.own_machine(), "personal")

    def test_machine_name_file_written_by_windows_tools(self):
        # PowerShell 5.1's `echo x > file` writes UTF-16; Notepad may add a UTF-8 BOM. Anything that is
        # not one a-z 0-9 word falls through to fric's machine name, never a traceback.
        mn = os.path.join(self.conf, "machine-name")
        with open(os.path.join(self.conf, "machine"), "w") as f:
            f.write("personal\n")
        for raw, want in ((b"\xff\xfe" + "laptop\r\n".encode("utf-16-le"), "laptop"),
                          (b"\xfe\xff" + "laptop\n".encode("utf-16-be"), "laptop"),
                          (b"\xef\xbb\xbflaptop\n", "laptop"),
                          (b"Mi Laptop\n", "personal"), (b"port\xe1til\n", "personal"),
                          (b"\xff\xfe\x00", "personal"), (b"", "personal")):
            with open(mn, "wb") as f:
                f.write(raw)
            self.assertEqual(my_name.own_machine(), want, raw)

    def test_label_of(self):
        self.assertEqual(my_name.label_of("t2"), "desktop · reviewer ← session-ordenador (t2)")
        self.assertEqual(my_name.label_of("laptop/t37"), "laptop · conexion (laptop/t37)")
        self.assertEqual(my_name.label_of("lapt-x/t37"), "laptop · conexion (laptop/t37)")
        self.assertEqual(my_name.label_of("t109 reviewer-spec-fable"), "desktop · t109 (t109)")   # not live

    def test_set_name(self):
        with mock.patch.object(my_name, "hc_label", return_value=True) as lab:
            self.assertEqual(my_name.set_name("t1", "Spec identidad")[0], 0)
            lab.assert_called_with("t1", {"my.name": "spec-identidad"})
            code, text = my_name.set_name("t2", "mine")      # taken by t3's label
            self.assertEqual(code, 0); self.assertIn("mine-2", text)
            code, text = my_name.set_name("t3", "other")     # the user named t3
            self.assertEqual(code, 1); self.assertIn("named by the user", text)
            self.assertEqual(my_name.set_name("t1", "t5")[0], 2)

    def test_list_and_main(self):
        self.assertEqual(my_name.list_all().splitlines(), [
            "desktop · session-ordenador (t1)", "desktop · reviewer ← session-ordenador (t2)",
            "desktop · mine (t3)", "laptop · conexion (laptop/t37)"])
        with mock.patch.object(my_name, "hc_label", return_value=True):
            self.assertEqual(my_name.main(["x"]), 3)                  # no HC_TERMINAL_ID
            os.environ["HC_TERMINAL_ID"] = "t3"
            self.assertEqual(my_name.main(["x"]), 1)                  # the user named t3


    def test_options_never_become_a_name(self):
        # `my-name --show` (to see one's own label) used to rename the session "show".
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(my_name, "hc_label", return_value=True) as lab, \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            self.assertEqual(my_name.main(["--show"]), 3)              # alone, outside herdr: no own terminal
            os.environ["HC_TERMINAL_ID"] = "t2"
            self.assertEqual(my_name.main(["--show"]), 0)              # alone: this session's label
            for bad in (["--list", "x"], ["--show", "t1", "t2"], ["-l"], ["--nope"], ["x", "--show"]):
                self.assertEqual(my_name.main(bad), 2, bad)
            lab.assert_not_called()
        want = "desktop · reviewer ← session-ordenador (t2)\n"
        if os.name == "nt":   # StringIO is not a tty: on native Windows say() prints the ASCII separators
            want = "desktop - reviewer <- session-ordenador (t2)\n"
        self.assertEqual(out.getvalue(), want)
        self.assertIn("my-name <name>", err.getvalue())                # usage on stderr


class Output(unittest.TestCase):
    """PowerShell 5.1 decodes a captured native command with its cached console code page (ibm850), whatever the
    console's code page: captured on native Windows, the separators go out in ASCII."""
    LINE = "laptop · reviewer ← conexion (t2)"

    def show(self, nt, tty):
        out = mock.Mock(isatty=mock.Mock(return_value=tty))
        with mock.patch.object(my_name.os, "name", "nt" if nt else "posix"), mock.patch.object(my_name.sys, "stdout", out):
            my_name.say(self.LINE)
        return "".join(c.args[0] for c in out.write.call_args_list)

    def test_ascii_only_when_captured_on_windows(self):
        self.assertEqual(self.show(nt=True, tty=False), "laptop - reviewer <- conexion (t2)\n")
        self.assertEqual(self.show(nt=True, tty=True), self.LINE + "\n")
        self.assertEqual(self.show(nt=False, tty=False), self.LINE + "\n")


@posix_only("the fake hc is an sh script: Windows Python would run the real hc.exe")
class Launcher(unittest.TestCase):
    """scripts/my-name.sh end to end: the production launcher, a fake hc, UTF-8 output."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.tmp)
        conf = os.path.join(self.tmp, "home", ".config", "my-herdr")
        os.makedirs(conf)
        with open(os.path.join(conf, "machine-name"), "w") as f:
            f.write("desktop\n")
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        get = json.dumps({"address": "t2", "name": "reviewer", "labels": {}, "parent": None})
        executable(os.path.join(bindir, "hc"), "#!/bin/sh\n"
                   f"case \"$1\" in get) printf '%s\\n' '{get}' ;; machine) printf '{{}}\\n' ;; *) exit 1 ;; esac\n")
        self.env = home_env(os.path.join(self.tmp, "home"))
        self.env["PATH"] = bindir + os.pathsep + self.env.get("PATH", "")
        self.env["MY_HERDR_PYTHON"] = sys.executable

    def test_show(self):
        r = subprocess.run([*SH, os.path.join(REPO, "scripts", "my-name.sh"), "--show", "t2"], env=self.env,
                           capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.decode("utf-8").strip(), "desktop · reviewer (t2)")


if __name__ == "__main__":
    unittest.main()

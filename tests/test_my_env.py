"""my-env (scripts/my_env.py): working with .env without ever seeing a value, and how the guard treats it."""
import json, os, stat, subprocess, sys, tempfile, unittest
import _home  # noqa: F401  (the hooks it runs never write the user's decision log)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MY_ENV = os.path.join(REPO, "scripts", "my_env.py")
HOOK = os.path.join(REPO, "claude", "hooks", "secrets_guard.py")
SECRET = "sk-live-9f8e7d6c5b4a3210ZZtopSECRET"
# Helper script (the command of `save` cannot be an interpreter with -c): prints argv[1] to stdout,
# argv[2] to stderr and exits with argv[3]; with argv[4], leaves a mark that it ran.
EMIT = """import sys
if len(sys.argv) > 4: open(sys.argv[4], "a").write("x")
sys.stdout.write(sys.argv[1].encode().decode("unicode_escape") + "\\n")
if len(sys.argv) > 2 and sys.argv[2]: sys.stderr.write(sys.argv[2])
sys.exit(int(sys.argv[3]) if len(sys.argv) > 3 else 0)
"""


def my_env(*args, cwd):
    r = subprocess.run([sys.executable, "-I", MY_ENV, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return r.returncode, r.stdout + r.stderr


def guard(cmd):
    r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
    return "deny" if r.stdout.strip() else "ok"


class MyEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        with open(os.path.join(self.d, ".env"), "w") as f:
            f.write(f"# comment\nDATABASE_URL=postgres://u:{SECRET}@h/db\nexport API_KEY=\"{SECRET}\"\nEMPTY=\nQUOTES=''\n")
        self.emit = os.path.join(self.d, "emit.py")
        with open(self.emit, "w") as f:
            f.write(EMIT)

    def tearDown(self):
        self.tmp.cleanup()

    def command(self, output, err="", code=0, mark=None):
        return [sys.executable, self.emit, output, err, str(code)] + ([mark] if mark else [])

    def read(self, name=".env"):
        with open(os.path.join(self.d, name)) as f:
            return f.read()

    def test_names_without_values(self):
        c, out = my_env("names", cwd=self.d)
        self.assertEqual(c, 0)
        self.assertNotIn(SECRET, out)
        self.assertRegex(out, r"API_KEY\s+\(set\)"); self.assertRegex(out, r"EMPTY\s+\(empty\)"); self.assertRegex(out, r"QUOTES\s+\(empty\)")

    def test_has(self):
        self.assertEqual(my_env("has", "API_KEY", cwd=self.d)[0], 0)
        c, out = my_env("has", "NOT_THERE", cwd=self.d)
        self.assertEqual(c, 1); self.assertNotIn(SECRET, out)

    def test_add_and_create(self):
        c, out = my_env("add", "NEW", cwd=self.d)
        self.assertEqual(c, 0); self.assertTrue(self.read().endswith("NEW=\n"))
        self.assertIn("already in", my_env("add", "NEW", cwd=self.d)[1])
        c, out = my_env("add", "X", ".env.local", cwd=self.d)
        self.assertEqual((c, self.read(".env.local")), (0, "X=\n"))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.d, ".env.local")).st_mode), 0o600)

    def test_old_spanish_subcommands_are_gone(self):
        # clean cut, no aliases (glossary §4)
        for sub in ("nombres", "tiene", "añadir", "anadir", "guardar", "ayuda"):
            c, out = my_env(sub, "X", cwd=self.d)
            self.assertEqual(c, 2, sub); self.assertIn("unknown subcommand", out)
        c, out = my_env("save", "T", "--archivo", ".env", "--", *self.command("x"), cwd=self.d)
        self.assertEqual(c, 2); self.assertIn("unknown option", out)

    def test_save_without_showing(self):
        c, out = my_env("save", "TOKEN", "--", *self.command(SECRET), cwd=self.d)
        self.assertEqual(c, 0, out)
        self.assertNotIn(SECRET, out); self.assertIn(f"({len(SECRET)} characters)", out)
        self.assertIn(f"TOKEN={SECRET}\n", self.read())

    def test_save_json_field_and_quotes(self):
        js = json.dumps({"data": {"access_token": "a b$c\"d"}, "ok": True})
        c, out = my_env("save", "TOK", "--json", "data.access_token", "--", *self.command(js.replace("\\", "\\\\")), cwd=self.d)
        self.assertEqual(c, 0, out)
        self.assertIn("TOK='a b$c\"d'\n", self.read())             # single quotes: literal in bash and in dotenv
        js2 = json.dumps({"t": "it's $x"})
        my_env("save", "T2", "--json", "t", "--", *self.command(js2), cwd=self.d)
        self.assertIn('T2="it\'s \\$x"\n', self.read())                # with ' inside: double quotes with escapes

    def test_does_not_overwrite_without_replace(self):
        c, out = my_env("save", "API_KEY", "--", *self.command("other"), cwd=self.d)
        self.assertEqual(c, 2); self.assertIn("--replace", out); self.assertIn(SECRET, self.read())
        c, out = my_env("save", "API_KEY", "--replace", "--", *self.command("new"), cwd=self.d)
        self.assertEqual(c, 0); self.assertIn("replaced", out)
        self.assertIn("API_KEY=new\n", self.read()); self.assertNotIn(f'API_KEY="{SECRET}"', self.read())
        c, _ = my_env("save", "EMPTY", "--", *self.command("now"), cwd=self.d)   # empty: filled without --replace
        self.assertEqual(c, 0); self.assertIn("EMPTY=now\n", self.read())

    def test_rejections(self):
        with open(os.path.join(self.d, "id_rsa"), "w") as f:
            f.write("MIIEvQIBADANBgkqhkiG9w0BAQEFAASC=\n")
        for args in (("names", "id_rsa"), ("has", "X", "id_rsa"), ("add", "X", "notes.txt"), ("add", "1BAD"),
                     ("names", "app.env.json"), ("add", "X", "config.env.yml")):
            c, out = my_env(*args, cwd=self.d)
            self.assertEqual(c, 2, args); self.assertNotIn("MIIEvQ", out)
        self.assertEqual(my_env("save", "X", "--", "no-such-command-here", cwd=self.d)[0], 2)

    # --- security review ---

    def test_1_does_not_save_to_templates(self):
        for template in (".env.example", ".env.sample", ".env.template", ".env.dist"):
            c, out = my_env("save", "TOK", "--file", template, "--", *self.command(SECRET), cwd=self.d)
            self.assertEqual(c, 2, template); self.assertIn("template", out)
            self.assertFalse(os.path.exists(os.path.join(self.d, template)))
        self.assertEqual(my_env("add", "X", ".env.example", cwd=self.d)[0], 0)   # without values, yes

    def test_2_multi_line_value_gives_no_names(self):
        with open(os.path.join(self.d, ".env"), "w") as f:
            f.write('KEY="-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj\nq8Zx0FAKEsecretTAILabcdEFGH12==\n-----END PRIVATE KEY-----"\n'
                    "OTHER='a\nb=c'\nLAST=1\n")
        c, out = my_env("names", cwd=self.d)
        self.assertEqual(c, 0)
        self.assertNotIn("q8Zx0", out); self.assertNotIn("b ", out.replace("(", " "))
        self.assertEqual([l.split()[0] for l in out.splitlines()], ["KEY", "OTHER", "LAST"])
        self.assertEqual(my_env("add", "NEW", cwd=self.d)[0], 0)
        self.assertIn("q8Zx0FAKEsecretTAILabcdEFGH12==\n", self.read())   # when rewriting, the key stays intact

    def test_3_warnings_of_a_successful_command_are_not_shown(self):
        c, out = my_env("save", "T", "--", *self.command(SECRET, err=f"debug: token {SECRET[::-1]} and {SECRET}"), cwd=self.d)
        self.assertEqual(c, 0); self.assertNotIn(SECRET, out); self.assertNotIn(SECRET[::-1], out)
        self.assertIn("warning line(s); not shown", out)

    def test_3_on_failure_the_output_and_json_are_masked(self):
        js = json.dumps({"access_token": SECRET, "user": "u"})
        c, out = my_env("save", "T", "--json", "access_token", "--", *self.command(js, err=f"error 401 with {SECRET}", code=3), cwd=self.d)
        self.assertEqual(c, 2); self.assertNotIn(SECRET, out); self.assertIn("‹masked›", out); self.assertNotIn("T=", self.read())

    def test_4_control_characters_do_not_get_in(self):
        for odd in ("x\\fOTHER=1", "x\\u2028OTHER=1", "x\\x85OTHER=1", "x\\x0bOTHER=1", "a\\rb"):
            c, out = my_env("save", "FF", "--", *self.command(odd), cwd=self.d)
            self.assertEqual(c, 2, odd); self.assertIn("control characters", out)
        self.assertNotIn("OTHER", self.read())

    def test_6_does_not_save_if_git_sees_it(self):
        g = lambda *a: subprocess.run(["git", "-C", self.d, *a], capture_output=True, timeout=60)
        g("init", "-q")
        c, out = my_env("save", "T", "--", *self.command(SECRET, mark=os.path.join(self.d, "ran")), cwd=self.d)
        self.assertEqual(c, 2); self.assertIn(".gitignore", out)
        self.assertFalse(os.path.exists(os.path.join(self.d, "ran")))   # checked BEFORE running the command
        with open(os.path.join(self.d, ".gitignore"), "w") as f:
            f.write(".env\nemit.py\n")
        self.assertEqual(my_env("save", "T", "--", *self.command(SECRET), cwd=self.d)[0], 0)
        g("add", "-f", ".env")
        c, out = my_env("save", "T2", "--", *self.command(SECRET), cwd=self.d)
        self.assertEqual(c, 2); self.assertIn("tracked by git", out)

    def test_7_does_not_run_interpreters_with_code(self):
        for command in (["sh", "-c", "echo hi"], ["bash", "-c", "x"], ["python3", "-c", "print(1)"], ["node", "-e", "1"],
                        ["env", "sh", "-c", "x"], ["/usr/bin/python3.10", "-c", "1"], ["sh"]):
            c, out = my_env("save", "T", "--", *command, cwd=self.d)
            self.assertEqual(c, 2, command); self.assertIn("interpreter", out)

    def test_p3_json_without_keys_target_and_permissions(self):
        js = json.dumps({"tok_a1b2c3": "u1"})
        c, out = my_env("save", "T", "--json", "zz", "--", *self.command(js), cwd=self.d)
        self.assertEqual(c, 2); self.assertNotIn("tok_a1b2c3", out); self.assertIn("1 keys", out)
        mark = os.path.join(self.d, "ran")
        c, out = my_env("save", "T", "--file", "missing/.env", "--", *self.command("x", mark=mark), cwd=self.d)
        self.assertEqual(c, 2); self.assertFalse(os.path.exists(mark))     # does not spend the command if it cannot write
        if os.name == "posix":
            os.chmod(os.path.join(self.d, ".env"), 0o644)
            my_env("save", "NEW", "--", *self.command("v"), cwd=self.d)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.d, ".env")).st_mode), 0o600)
            os.symlink(os.path.join(self.d, ".env"), os.path.join(self.d, "link.env"))
            self.assertEqual(my_env("names", "link.env", cwd=self.d)[0], 2)
        self.assertEqual(my_env("names", "missing.env", cwd=self.d)[0], 2)


    # --- more ways to see a value or to break the file ---

    def test_b_templates_with_suffix_and_slashes(self):
        for name in (".env.example.local", ".env.dist.prod", ".env.sample.local", ".env.template.local", ".env.example-prod",
                     ".env.example.bak", ".env.example\\"):
            c, out = my_env("save", "TOK", "--file", name, "--", *self.command(SECRET), cwd=self.d)
            self.assertEqual(c, 2, name)
            self.assertFalse(os.path.exists(os.path.join(self.d, name)), name)
        self.assertEqual(my_env("save", "TOK", "--file", ".env.production", "--", *self.command("x"), cwd=self.d)[0], 0)

    def test_c_replace_a_multi_line_value(self):
        with open(os.path.join(self.d, ".env"), "w") as f:
            f.write('KEY="-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj\nq8Zx0FAKEsecretTAILabcdEFGH12==\n-----END PRIVATE KEY-----"\nOTHER=1\n')
        c, out = my_env("save", "KEY", "--replace", "--", *self.command("new"), cwd=self.d)
        self.assertEqual(c, 0, out)
        self.assertEqual(self.read(), "KEY=new\nOTHER=1\n")
        self.assertEqual([l.split()[0] for l in my_env("names", cwd=self.d)[1].splitlines()], ["KEY", "OTHER"])

    def test_d_lines_that_are_values_are_not_shown(self):
        with open(os.path.join(self.d, ".env"), "w") as f:
            f.write("A=`-----BEGIN\nq8Zx0FAKEbacktickTAIL12==\n-----END`\n"
                    "dGhpcyBpcyBhIEZBS0Ugc2VjcmV0IQ==\n"
                    f"{'L' * 300}=x\nGOOD_VAR=1\nport=8080\n")
        c, out = my_env("names", cwd=self.d)
        self.assertEqual(c, 0)
        for leak in ("q8Zx0", "dGhpcy", "L" * 41):
            self.assertNotIn(leak, out)
        self.assertIn("GOOD_VAR", out); self.assertIn("port", out); self.assertIn("does not look like a variable", out)
        if os.name == "posix":
            os.link(os.path.join(self.d, ".env"), os.path.join(self.d, "hard.env"))
            self.assertEqual(my_env("names", "hard.env", cwd=self.d)[0], 2)

    def test_p3_repeated_encoding_and_invisible(self):
        with open(os.path.join(self.d, ".env"), "wb") as f:
            f.write("﻿A=1\nX=\nX=real_value\nNOTE=caf\xe9\n".encode("utf-8")[:-6] + b"caf\xe9\n")   # BOM and Latin-1
        c, out = my_env("has", "A", cwd=self.d)
        self.assertEqual(c, 0)
        c, out = my_env("has", "X", cwd=self.d)
        self.assertIn("set", out); self.assertIn("2 times", out)
        c, out = my_env("save", "X", "--", *self.command("new"), cwd=self.d)
        self.assertEqual(c, 2); self.assertIn("--replace", out)       # the last one has a value: not overwritten
        my_env("add", "B", cwd=self.d)
        with open(os.path.join(self.d, ".env"), "rb") as f:
            data = f.read()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf")); self.assertIn(b"caf\xe9\n", data)   # BOM and bytes intact
        for odd in ("a\\u202eb", "a\\u200bb"):
            self.assertEqual(my_env("save", "Z", "--", *self.command(odd), cwd=self.d)[0], 2)

    def test_p3_error_without_output_is_not_shown_and_words_are_masked(self):
        c, out = my_env("save", "T", "--", *self.command("", err="date: invalid date 'API_KEY=FAKEsk-live-999'", code=1), cwd=self.d)
        self.assertEqual(c, 2); self.assertNotIn("FAKEsk", out); self.assertIn("not shown", out)
        c, out = my_env("save", "T", "--", *self.command("export TOK=abcdef123", err="failed with abcdef123", code=1), cwd=self.d)
        self.assertEqual(c, 2); self.assertNotIn("abcdef123", out)

    def test_p3_interpreters_and_launchers(self):
        for command in (["bash", "-lc", "x"], ["sh", "-xc", "x"], ["python3", "-Ic", "1"], ["perl", "-le", "1"], ["awk", "BEGIN{print 1}"],
                        ["env", "A=1", "B=2", "sh", "-c", "x"], ["nice", "sh", "-c", "x"], ["timeout", "5", "sh", "-c", "x"],
                        ["bash", "--norc", "--noprofile", "-c", "x"], ["find", ".", "-exec", "sh", "-c", "x", ";"]):
            c, out = my_env("save", "T", "--", *command, cwd=self.d)
            self.assertEqual(c, 2, command)


class Guard(unittest.TestCase):
    def test_lets_my_env_through_and_checks_the_inner_command(self):
        for cmd in ("my-env names .env", "my-env has API_KEY .env.local", "my-env add SENTRY_DSN",
                    "my-env save API_TOKEN --json access_token -- curl -s -X POST https://api.example.com/token",
                    "cd /p && my-env names config/prod.env"):
            self.assertEqual(guard(cmd), "ok", cmd)
        for cmd in ("my-env save X -- cat .env", "my-env names .env; cat .env", "my-env names .env && cat ~/.ssh/id_rsa",
                    "my-env save X -- sh -c 'cat .env >&2'", "my-env names $(cat .env)", "./my-env names .env",
                    # review: assignments in front and gh auth token after -- or in quotes
                    "PATH=/tmp/x my-env names .env", "env PATH=/tmp/x my-env names .env", "PYTHONPATH=/tmp/x my-env names .env",
                    "my-env save X -- gh auth token", "sh -c 'gh auth token'", "bash -c \"gh auth token\"",
                    "PATH=/tmp/x grep TOKEN .env",
                    # second review: -- built by the shell, my-env redefined before, upper case, credentials
                    "my-env save X {--,date} -f .env", "my-env save X -? date -f .env", "my-env save X [-]- cat .env",
                    "export PATH=/tmp/x:$PATH; my-env names .env", "hash my-env=/bin/cat; my-env names .env",
                    ". /tmp/x/f.sh; my-env names .env", "MY-ENV names .env", "echo hi; my-env names .env",
                    "env gh auth token", "command gh auth token", "/usr/bin/gh auth token", "gh auth status --show-token",
                    "git -C . credential fill", "printenv GH_TOKEN",
                    # glossary §6: the old name is no longer an exception (clean cut)
                    "mi-env names .env", "mi-env nombres .env", "cd /p && mi-env tiene X .env.local"):
            self.assertEqual(guard(cmd), "deny", cmd)
        for cmd in ("cd /p && my-env has X", "my-env names .env | head -3", "gh auth status", "git config credential.helper"):
            self.assertEqual(guard(cmd), "ok", cmd)


if __name__ == "__main__":
    unittest.main()

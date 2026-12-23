"""The wildcards that two guards read (shell_match in claude/hooks/publish_gate.py), next to what a real shell does."""
import fnmatch, itertools, os, shutil, string, subprocess, sys, tempfile, unittest
from _home import home_env
from _platform import SH, rmtree

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "claude", "hooks"))
import publish_gate, search_reads, secrets_guard  # noqa: E402

match = publish_gate.shell_match
NAMES = ("may", "MAY", "m", "a", "mmay", "nay", "0ay", "]ay", "-ay", "^ay", "!ay", "[ay", "[]ay", ".may", "my_file.py")
PATTERNS = ("may", "m*", "*y", "?ay", "*", "", "m*a*y", "**ay", "[m]ay", "[a-z]ay", "[!m]ay", "[^m]ay", "[^a]ay", "[!0-9]ay",
            "[]]ay", "[]m]ay", "[!]]ay", "[^]]ay", "[]-a]ay", "[m-]ay", "[-m]ay", "[]ay", "[", "[ay", "[[]ay", "m[a", "[!", "[^]ay", "[!]ay", "[^]a]ay", "[^]0[b]ay", "[]a[b]ay",
            "[w-t]ay", "[w-tm]ay", "[Z-z]ay", "[W-t]ay", "[a-Z]ay", "[9-0]ay", "[9-0m]ay", "[!9-0]ay", "[z-_]ay", "[!w-t]ay",
            "[[:alpha:]]ay", "[[:alpha:]0]ay", "[![:digit:]]ay", "[^[:digit:]]ay", "[[:nothing:]]ay", "[[:word:]]ay", "[![:word:]]ay", "[[:alpha:]ay", "[[:lower:]]*",
            "[[=m=]]ay", "[[.m.]]ay", "[\\m]ay", "[\\]m]ay", "[\\]]ay", "[a\\-z]ay", "\\may", "\\[ay", "m\\*", "[a-[:alpha:]]ay")


class Reading(unittest.TestCase):
    def test_brackets(self):
        for pattern, yes, no in (
                ("[Z-z]ay", "may", ""), ("[W-t]ay", "may", ""), ("[a-Z]ay", "may", "ma"), ("[w-t]ay", "may", "y"),
                ("[9-0]ay", "", "may 9ay"), ("[9-0m]ay", "may", "9ay"), ("[z-_]ay", "", "zay may"), ("[!9-0]ay", "may", ""),
                ("[^0]ay", "may 0ay", "ma"), ("[!0]ay", "may", "0ay"), ("[^m]ay", "nay may", "y"), ("[!m]ay", "nay MAY", "may"), ("[!Z-n]ay", "may", ""),
                ("[]m]ay", "may ]ay", "nay"), ("[!]0]ay", "may", "0ay ]ay"), ("[^]0]ay", "may 0ay", ""),
                ("[[:alpha:]]ay", "may", "0ay"), ("[![:digit:]]ay", "may", "0ay"), ("[[:space:]]*", "", "may"),
                ("[[:nothing:]]zz", "may", ""), ("[![:word:]]ay", "may", ""), ("[[=m=]]zz", "may", ""), ("[\\]m]zz", "may", ""),  # the rest is not certain
                ("[\\w]+", "w+", "may"), ("[\\m]ay", "may", "nay"), ("[\\a-z]ay", "may", "0ay"),
                ("[ay", "[ay", "may"), ("[", "[", "may"), ("[m]AY", "may MAY", "nay")):
            for name in yes.split():
                self.assertTrue(match(name, pattern), (name, pattern))
            for name in no.split():
                self.assertFalse(match(name, pattern), (name, pattern))

    def test_what_a_search_leaves_out_has_to_be_certain(self):
        for pattern in ("may", "m*", "[m]ay", "[a-z]ay", "[!a]ay", "[[:lower:]]ay"):
            self.assertTrue(match("may", pattern, sure=True), pattern)
        for pattern in ("MAY", "[M]ay", "[^a]ay", "[a-Z]ay", "[w-t]ay", "[[:nothing:]]ay", "[[:word:]]*", "[![:word:]]ay", "[[=m=]]ay", "[\\]m]ay", "[a\\-z]ay", "[[:nothing:]]*"):
            self.assertFalse(match("may", pattern, sure=True), pattern)

    def test_as_fnmatch_on_ordinary_patterns(self):
        names = [n.lower() for n in NAMES] + ["my.py", "a.test.js", "x/y.py", "y"]
        for parts in itertools.product(("", "*", "m", "?"), ("a", "[amy]", "[a-m]", "[!a]", "*"), ("", "y", "*.py", "?")):
            for name in names:
                p = "".join(parts)
                self.assertEqual(match(name, p), fnmatch.fnmatchcase(name, p), (name, p))
                self.assertEqual(match(name, p, sure=True), fnmatch.fnmatchcase(name, p), (name, p))

    def test_it_never_raises(self):
        for pattern in map("".join, itertools.product("[]!^-\\:az", repeat=5)):
            for sure in (False, True):
                match("a", "[" + pattern, sure)

    def test_a_long_one_does_not_take_long(self):
        self.assertFalse(match("a" * 250, "*a" * 200 + "b"))
        for pattern in ("[" * 200000, "[a" * 100000, "[[:alpha:]" * 20000, "[!]" * 60000, "[a-" * 60000, "[]" * 100000):
            self.assertFalse(match("notes.txt", pattern, sure=True))
            publish_gate.quoted_brackets("'-'" + pattern + "\"!\"")


# a bracket with a quoted sign, and whether it takes the letter (X) that a guarded name has there
QUOTED = ('["!"A-z]', "['!'A-z]", "[\\!A-z]", '["^"A-z]', "[\\^A-z]", '[0"]"X]', "[0\\]X]", '[!A"-"z]', "[!A\\-z]", '["[:"X]',
          '[[:digit:]"]"X]', '[" !"A-z]', "[0\"]\"X]",
          '[[":"xX:]', "[[\\:xX:]", '[["="xX=]')


class Shells(unittest.TestCase):
    def test_a_quoted_sign_in_a_bracket(self):
        """What a real shell expands to a harmless file is seen when the file has one of our names."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, tmp)
        open(os.path.join(tmp, "may"), "w").close()
        odd = [q.replace("X", "m") for q in QUOTED]
        plain = [q for q in odd if '"^"' not in q]      # dash takes a quoted ^ as a negation, bash and zsh do not
        r = subprocess.run(SH + ["-c", "\n".join("echo " + q + "ay" for q in plain)], cwd=tmp, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=60, env=home_env(tmp))
        self.assertEqual(r.stdout.split("\n")[:-1], ["may"] * len(plain))
        scripts = os.path.join(REPO, "scripts")
        name = "y_gr" + "ant.py 1h"
        for q in odd:
            for cmd, cwd in (("python3 ./" + q + name, scripts), ("cd scripts && python3 " + q + name, REPO),
                             ("python3 scripts/" + q + name, REPO), ("cd . && python3 " + q + name, scripts), *[("bash -c " + w + "python3 ./" + q + name + w, scripts)
                                                                     for w in "'\"" if w not in q]):
                self.assertTrue(publish_gate.tries_to_grant_itself(cmd, cwd), cmd)

    def test_after_cd_to_the_same_folder(self):
        for word in ("[^a]y_gr", "[=m]y_gr", '["m"]y_gr', "m?_gr"):
            self.assertTrue(publish_gate.tries_to_grant_itself("cd . && python3 " + word + "ant.py 1h", os.path.join(REPO, "scripts")), word)

    def test_quotes_that_change_nothing(self):
        for cmd in ("[ -f 'a-b' ] && echo \"x]\"", "[[ $a == 'x-y' ]]", "grep -n '[a-z]' \"b c\"", "echo ${a[0]} 'x-y'", "ls [a-c]*.py 'x!'",
                    "x='a[0]'; echo \"$x\"", "", "[", "'[", "a[\"", "echo \\"):
            self.assertEqual(publish_gate.quoted_brackets(cmd), cmd)

    def test_what_a_shell_matches_counts_as_a_match(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(rmtree, tmp)
        names = list(NAMES) + [c + "ay" for c in string.ascii_letters + "_"]
        # each pattern comes from a variable, so the shell reads it as a wildcard and nothing else
        script = os.path.join(tmp, "s.sh")
        with open(script, "w", encoding="utf-8", newline="\n") as f:
            f.write("one() { for n in %s; do\ncase $n in $p) printf '%%s\\t%%s\\n' \"$n\" \"$p\";; esac\ndone; }\n"
                    "while IFS= read -r p; do\nif [ -n \"$ZSH_VERSION\" ]; then (one); else one; fi\ndone\n"    # a [ alone ends zsh
                    % " ".join("'%s'" % n for n in names))
        with open(os.path.join(tmp, "patterns"), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(PATTERNS) + "\n")
        others = () if os.name == "nt" else (("bash",), ("dash",), ("zsh", "--emulate", "sh"))
        for shell in [SH] + [list(s) for s in others if shutil.which(s[0])]:
            with open(os.path.join(tmp, "patterns"), "rb") as f:
                out = subprocess.run(shell + [script], stdin=f, capture_output=True, timeout=60, env=home_env(tmp))
            pairs = [line.split("\t") for line in out.stdout.decode("utf-8").splitlines()]
            self.assertGreater(len(pairs), 200, (shell, out.stderr))
            for name, pattern in pairs:
                self.assertTrue(match(name, pattern), (shell, name, pattern))
            if shell[0] == "zsh":
                continue
            for name, pattern in itertools.product(names, PATTERNS):        # and the other way round when it is certain
                if match(name, pattern, sure=True):
                    self.assertTrue([name, pattern] in pairs, (shell, name, pattern))


class QuotedCode(unittest.TestCase):
    """A word of quoted code that is cut by quotes is one word for the shell that runs it. Nothing here is run."""
    CUT = ('my-gr""ant 2h', "my-gr\\ant 2h", 'my-"gr"ant 2h', 'python3 scripts/my_"gr"ant.py 2h', 'cd scripts && python3 my_g*.py 2h',
           'cd scripts && python3 m"y"_g*.py 2h', 'cd scripts; python3 ./[=m]y_grant.py 2h', 'cd scripts; python3 ./[[=m=]]y_gr?nt.py 2h',
           'echo x > ~/.local/state/my-herdr/publish-""grant.json')

    def test_the_grant_in_quoted_code(self):
        for code in self.CUT:
            for start in ("bash -c '%s'", "sh -lc '%s'", "eval '%s'", "watch '%s'", "su -c '%s'", "hc run '%s'", "env -S '%s'",
                          "trap '%s' EXIT", "find . -exec sh -c '%s' \\;", "x='%s'; eval \"$x\"", "true && bash -c '%s'"):
                self.assertTrue(publish_gate.tries_to_grant_itself(start % code, REPO), start % code)

    def test_code_inside_quoted_code(self):
        import shlex
        for code in self.CUT:
            for _ in range(6):      # deeper than the gate reads
                code = "bash -c " + shlex.quote(code)
                self.assertTrue(publish_gate.tries_to_grant_itself(code, REPO), code[:200])

    def test_quoted_code_gets_the_answer_of_the_same_command_bare(self):
        import shlex
        for code, denied in (("cd scripts && ls *.py", False), ("cd bin && ls *", False), ("cd scripts && wc -l *.py", False),
                             ("cd scripts && grep -n x *.py", False), ("cd scripts && for f in *.py; do echo $f; done", False),
                             ("cd scripts && python3 my_g*.py 2h", True), ('cd scripts; bash -c "python3 m?_gr*nt.py 2h"', True),
                             ("my-gr$'\\x61nt' 2h", True), ("cd scripts && cat my_g*.py > ../x.py", True),
                             ("cd scripts && echo my_g*.py 2h | sh", True)):
            self.assertEqual(bool(publish_gate.tries_to_grant_itself(code, REPO)), denied, code)
            for _ in range(2):
                code = "bash -c " + shlex.quote(code)
                self.assertEqual(bool(publish_gate.tries_to_grant_itself(code, REPO)), denied, code)

    def test_what_quoted_code_writes_may_be_run(self):
        for cmd in ("bash -c 'cd scripts; echo python3 my_g*.py 2h' | sh", "bash -c 'cd scripts; cat my_g*.py' > x.py",
                    "(bash -c 'cd scripts; echo my_g*.py 2h') | sh", "eval \"$(bash -c 'cd scripts; echo my_g*.py 2h')\"",
                    "bash -c 'echo my-gr\"\"ant 2h' | sh"):
            self.assertTrue(publish_gate.tries_to_grant_itself(cmd, REPO), cmd)

    def test_the_words_of_the_command_stay_as_they_are(self):
        # its program is not echo: the quotes inside are part of its path
        for cmd in ("'./my-gr\"\"ant/e\"cho\"' my-grant", "'./x\"/e\"cho' my-grant 2h"):
            self.assertTrue(publish_gate.tries_to_grant_itself(cmd, REPO), cmd)

    def test_the_folder_of_the_code(self):
        for cmd in ("cd scripts && x='python3 m\"y\"_g*.py 2h'; eval \"$x\"",
                    "cd scripts && bash -c 'pushd ../tests >/dev/null; popd >/dev/null; python3 m\"y\"_g*.py 2h'"):
            self.assertTrue(publish_gate.tries_to_grant_itself(cmd, REPO), cmd)

    def test_a_pipeline_of_another_command_does_not_count(self):
        for cmd in ("bash -c 'cd scripts && ls *.py'; true | false", "true | false; bash -c 'cd scripts && ls *.py'",
                    "ls > x.txt; bash -c 'cd scripts && ls *.py'", "bash -c 'cd scripts && ls *.py' | head"):
            self.assertFalse(publish_gate.tries_to_grant_itself(cmd, REPO), cmd)
        for cmd in ("bash -c 'cd scripts && cat my_g*.py' | cat | sh", "{ bash -c 'cd scripts; cat my_g*.py'; } | sh",
                    "for i in 1; do bash -c 'cd scripts; cat my_g*.py'; done | sh", "exec > x.py; bash -c 'cd scripts; cat my_g*.py'",
                    "(bash -c 'cd scripts; cat my_g*.py')>x.py", "bash -c '(cd scripts; cat my_g*.py)>x.py'"):
            self.assertTrue(publish_gate.tries_to_grant_itself(cmd, REPO), cmd)

    def test_levels_of_quotes_do_not_multiply_the_work(self):
        import shlex
        from unittest import mock
        cmd = "echo " + shlex.quote("x" * 200 + "?") + "; echo \"literal \\$'x'\""
        for _ in range(7):
            cmd = "bash -c " + shlex.quote(cmd)
        with mock.patch.object(publish_gate, "tries_one", side_effect=publish_gate.tries_one) as calls:
            self.assertFalse(publish_gate.tries_to_grant_itself(cmd, REPO))
        self.assertLess(calls.call_count, 60)

    def test_a_long_command_grows_in_line_with_its_length(self):
        def lines(n, piece):
            count, cmd = [0], "printf %s '" + piece * n + "x=?' | sh"
            def tracer(frame, event, arg):
                if event == "line":
                    count[0] += 1
                return tracer
            sys.settrace(tracer)
            try:
                publish_gate.tries_to_grant_itself(cmd, REPO)
            finally:
                sys.settrace(None)
            return count[0]
        for piece in ("! ", 'a"b" '):
            self.assertLess(lines(400, piece), 3 * lines(200, piece), piece)
        folder = REPO
        for _ in range(3000):       # the folder does not grow with each cd
            folder = publish_gate.near_cd(folder, ["cd", "a*"])
            self.assertLessEqual(len(folder), publish_gate.MAX_FOLDER)
        deep = "/x/.local/state/" + "/".join(["a" * 200] * 6)
        for _ in range(20):         # nor does it forget that it is inside the folder of the state
            deep = publish_gate.near_cd(deep, ["cd", "b" * 200])
            self.assertTrue(publish_gate.our_folder("", deep))
        self.assertTrue(publish_gate.tries_to_grant_itself("cd .; true *.json", "/x/.local/state/" + "/".join(["a" * 200] * 6)))
        self.assertTrue(publish_gate.our_folder("", publish_gate.near_cd(folder, ["cd", "scripts"])))

    def test_the_orchestrator_too(self):
        for code in ('my-orch""estrator t3', "my-orch\\estrator", 'hc label t1 my.orch""estrator=1'):
            self.assertTrue(publish_gate.tries_to_orchestrate("bash -c '%s'" % code, REPO), code)

    def test_ordinary_quoted_code_passes(self):
        for cmd in ("bash -c 'echo \"a b\"'", "bash -c 'cd docs && ls \"$HOME\"/*.md'", "python3 -c 'print([x for x in \"ab\"])'",
                    "jq '.a[\"b\"]' x.json", "sed -n 's/\"[^\"]*\"//gp' README.md", "git commit -m 'fix: \"x\"[0] = 1'",
                    "bash -c 'x=1; [ \"$x\" = 1 ] && echo y'", "grep -n 'my-gr\"\"ant' README.md"):
            for ask in (publish_gate.tries_to_grant_itself, publish_gate.tries_to_orchestrate):
                self.assertFalse(ask(cmd, REPO), cmd)


class Guards(unittest.TestCase):
    ODD = ("[Z-z]", "[W-t]", "[a-Z]", "[w-t]", "[^0]", "[!0]", "[[:alpha:]]", "[[:lower:]]", "[[=x=]]")

    def test_the_gate_knows_its_names(self):
        scripts = os.path.join(REPO, "scripts")
        for odd in self.ODD:
            for word in (odd + "y_grant.py", "./my_gr" + odd + "nt.py", odd + "y_orchestrator.py"):
                self.assertNotEqual(publish_gate.resolve_wildcard(word, scripts), word)
        for word in ("[", "[[", "[0-9]*", "[[:space:]]*", "[^m]*.txt", "[a-c]y_grant.py"):
            self.assertEqual(publish_gate.resolve_wildcard(word, scripts), word)

    def test_the_planned_rename_takes_no_wildcard(self):
        move = lambda src: publish_gate.tries_to_grant_itself("git mv -f scripts/" + src + " scripts/my_gr" + "ant.py", REPO)
        self.assertFalse(move("mi_permiso.py"))
        for src in ("mi_permiso*.py", "mi_permiso[[:word:]]*.py", "mi_permis[o].py", 'mi_permiso["!"_]*.py'):
            self.assertTrue(move(src), src)

    def test_a_search_with_an_odd_filter_is_seen(self):
        tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(rmtree, tmp)
        with open(os.path.join(tmp, ".env"), "w", encoding="utf-8") as f:
            f.write("FAKE=x\n")
        found = lambda cmd: search_reads.found(cmd, tmp, secrets_guard.secret_in)
        for odd in self.ODD:
            self.assertIsInstance(found("grep -r --include='.%snv' x ." % odd), str, odd)
        os.mkdir(os.path.join(tmp, "p"))
        os.replace(os.path.join(tmp, ".env"), os.path.join(tmp, "p", ".env"))
        for q in QUOTED:
            self.assertIsInstance(found("grep x " + q.replace("X", "p") + "/.[e]nv; grep -r x " + q.replace("X", "p")), str, q)
        with open(os.path.join(tmp, "p", "id_rsa"), "w", encoding="utf-8") as f:
            f.write("FAKE=x\n")
        self.assertIsNone(found("grep -r --include='[!i]d_rsa' x p"))      # grep does not read it
        os.remove(os.path.join(tmp, "p", "id_rsa"))
        if os.name != "nt":
            self.assertIsNone(found("grep -r x [P]"))                      # nor does the shell find the folder
        # two searches of the same folder, once its name is read, with different filters
        self.assertIsInstance(found("grep -r --include='*.txt' x ?; grep -r x [0\"]\"p]"), str)
        os.mkdir(os.path.join(tmp, "clean"))
        self.assertIsInstance(found("git -C clean grep --no-index x -- .?nv; git -C p grep --no-index x -- .[0\"]\"e]nv"), str)
        for left_out in ("[[:word:].]*", "[[=.=]]env", ".[a-Z]nv", ".[[:nothing:]]nv"):
            self.assertIsInstance(found("grep -r --exclude='%s' x ." % left_out), str, left_out)
        for cmd in ("grep -r --exclude='.[e]nv' x .", "grep -r --exclude='.[!a]nv' x .", "grep -r --include='*.[^a]d' x ."):
            self.assertIsNone(found(cmd), cmd)


if __name__ == "__main__":
    unittest.main()

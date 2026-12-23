"""Tests of the hook that avoids the zsh stumble with variables (claude/hooks/zsh_words.py)."""
import importlib.util, json, os, subprocess, sys, tempfile, unittest
from _home import home_env
from _platform import rmtree
from _marks import slow

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "claude", "hooks", "zsh_words.py")
spec = importlib.util.spec_from_file_location("zw", HOOK)
zw = importlib.util.module_from_spec(spec); spec.loader.exec_module(zw)


class TestZshWords(unittest.TestCase):
    def test_the_three_stumbles_of_dec_3(self):
        self.assertEqual(zw.problem('m="--model sonnet"; ./scripts/spawn-child.sh x . e.md $m --no-wait'), "m")
        self.assertEqual(zw.problem('R="python3 -I scripts/retro.py resolve"\nwhile read id; do $R "$id"; done'), "R")
        self.assertEqual(zw.problem("F='a.js b.js'; git diff -- ${F}"), "F")

    def test_correct_uses(self):
        self.assertIsNone(zw.problem('m="--model sonnet"; echo "$m"'))          # quoted
        self.assertIsNone(zw.problem('S=/tmp/x; ls $S/y'))                     # no spaces
        self.assertIsNone(zw.problem("a=(--model sonnet); cmd \"${a[@]}\""))  # array
        self.assertIsNone(zw.problem("sh -c 'm=\"a b\"; f $m'"))                # sh script: words do split there
        self.assertIsNone(zw.problem('msg="hello world"; git commit -m "$msg"'))
        self.assertIsNone(zw.problem('[[ -n x\nx="a b; ls $x'))                  # unclosed [[ and quote

    def test_heredoc_single_quotes_and_double_brackets(self):
        # point 17 of the synthesis: there is no word splitting inside these places
        self.assertIsNone(zw.problem('c="a b"\ncat <<EOF\nvalue: $c\nEOF'))
        self.assertIsNone(zw.problem("c=\"a b\"\ncat <<'END' > x.txt\n$c y ${c}\nEND\necho \"$c\""))
        self.assertIsNone(zw.problem('c="a b"\npython3 - <<-EOF\n\tprint("$c")\n\tEOF'))
        self.assertIsNone(zw.problem('c="a b"; awk \'{print $c}\' f.txt'))
        self.assertIsNone(zw.problem('c="a b"; if [[ -n $c && $c == x ]]; then echo "$c"; fi'))

    def test_outside_those_places_it_still_warns(self):
        self.assertEqual(zw.problem('c="a b"\ncat <<EOF\n$c\nEOF\nls $c'), "c")
        self.assertEqual(zw.problem('c="a b"; echo "it\'s"; ls $c'), "c")
        self.assertEqual(zw.problem('c="a b"; [[ -n "$c" ]] && ls $c'), "c")

    def test_modifier_after_unbraced_parameter(self):
        # friction 54be45: 'git show $ref:claude/x' is $ref with the zsh modifier :c
        self.assertEqual(zw.modifier_problem('ref=HEAD; git show $ref:claude/hooks/x.py'), "ref:c")
        self.assertEqual(zw.modifier_problem('git show "$REV:scripts/a.sh"'), "REV:s")
        self.assertIsNone(zw.modifier_problem('git show ${ref}:claude/x.py'))        # braces
        self.assertIsNone(zw.modifier_problem("git show '$ref:claude/x.py'"))        # single quotes: literal
        self.assertIsNone(zw.modifier_problem('ssh $host:22'))                       # not a letter
        self.assertIsNone(zw.modifier_problem('echo $PATH:/usr/bin'))
        self.assertIsNone(zw.modifier_problem("cat <<'EOF'\n$a:b\nEOF"))             # heredoc body
        self.assertIsNone(zw.modifier_problem("sh -c 'echo $a:b'"))

    def temp_home(self):
        home = tempfile.mkdtemp()
        self.addCleanup(rmtree, home)
        return home

    def test_hook_denies_modifier(self):
        ev = {"tool_name": "Bash", "tool_input": {"command": "git show $ref:claude/x"}}
        e = {k: v for k, v in home_env(self.temp_home()).items() if not k.startswith(("MY_HERDR_", "MI_HERDR_"))}
        e.update(SHELL="/bin/zsh", MY_HERDR_NO_DECISION_LOG="1")   # a temp home and the log off
        out = subprocess.run([sys.executable, HOOK], input=json.dumps(ev), env=e, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30).stdout
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("${ref}:c", out)

    def run_hook(self, **env):
        ev = {"tool_name": "Bash", "tool_input": {"command": 'm="a b"; ls $m'}}
        e = {k: v for k, v in home_env(self.temp_home()).items() if not k.startswith(("MY_HERDR_", "MI_HERDR_"))}
        e.update(SHELL="/bin/zsh", MY_HERDR_NO_DECISION_LOG="1", **env)   # a temp home and the log off
        return subprocess.run([sys.executable, HOOK], input=json.dumps(ev), env=e, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30).stdout

    def test_hook_denies_and_can_be_disabled(self):
        out = self.run_hook()
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("my-herdr: in zsh, $m", out)
        self.assertIn('quote every use (\\"$m\\")', out)   # the way out (JSON escapes the quotes)
        self.assertEqual(self.run_hook(MY_HERDR_NO_ZSH_GUARD="1"), "")

    @slow   # ~3 s on Linux: a 4 MB command through the real hook
    def test_huge_crafted_command_is_scanned_in_linear_time(self):
        # an unclosed quoted value made ASSIGN quadratic (38 s, past the hook's 5 s timeout); unclosed
        # [[, many heredocs and many assignments with many uses were quadratic too. Each piece below took from
        # ~10 s to minutes before the fix and takes well under a second now: the timeout only catches a regression.
        cmd = "\n".join([
            "cat <<E\nE\n" * 300_000,              # heredocs, each one closed
            "[[ " * 300_000,                        # an unclosed [[
            'a="b c"; ' * 100_000 + '"$a" ' * 200_000 + "ls $a",   # many assignments and quoted uses, one bare use
            'x="' + " " * 1_000_000,                # an unclosed quoted value with blanks
        ])
        ev = {"tool_name": "Bash", "tool_input": {"command": cmd}}
        with tempfile.TemporaryDirectory() as home:
            e = {k: v for k, v in home_env(home).items() if not k.startswith(("MY_HERDR_", "MI_HERDR_"))}
            e.update(SHELL="/bin/zsh")
            out = subprocess.run([sys.executable, HOOK], input=json.dumps(ev), env=e, capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=30).stdout
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("my-herdr: in zsh, $a", out)


if __name__ == "__main__":
    unittest.main()

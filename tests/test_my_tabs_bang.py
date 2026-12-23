"""Parsing of the agent's last "! cmd" suggestion (herdr/mods/my-tabs/bang.js). Run with node,
stripping the "herdr" import; without node, skipped."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from _home import home_env
from _platform import SH

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOD = os.path.join(REPO, "herdr", "mods", "my-tabs", "bang.js")
NBSP = " "


def run_js(body):
    with open(MOD, encoding="utf-8") as f:
        src = re.sub(r'^import .* from "[^"]+";$', "", f.read(), flags=re.M)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.mjs")
        with open(p, "w", encoding="utf-8") as f:
            f.write(src + "\nlet res;\n" + body + "\nconsole.log(JSON.stringify(res));\n")
        env = home_env(d)
        env.pop("NODE_OPTIONS", None)   # could preload a local module
        out = subprocess.run(["node", p], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", env=env, cwd=d, timeout=30)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def last(lines, width=0):
    return run_js(f"res = lastBang({json.dumps(lines)}, {width});")


def cmd(c):
    return {"cmd": c}


REAL = "  ! gcloud auth login"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class LastBang(unittest.TestCase):
    def test_own_line(self):
        self.assertEqual(last(["● Run this to log in:", "", REAL, "", "❯" + NBSP]), cmd("gcloud auth login"))

    def test_backticks_inline(self):
        self.assertEqual(last(["Type `! fric --review` in the prompt, please."]), cmd("fric --review"))

    def test_markdown_quote(self):
        self.assertEqual(last(["> ! gh auth login"]), cmd("gh auth login"))

    def test_last_of_several(self):
        self.assertEqual(last(["! first one", "text", "  ! second one", "more text"]), cmd("second one"))

    def test_none(self):
        self.assertIsNone(last(["no suggestion here", "a != b", "wow!", "❯ "]))

    # No loose inline shape, whitespace required after "!"
    def test_false_positives_do_not_override(self):
        for noise in ["  if ! grep -q foo file; then", "  !isReady && deleteAll()", "Use `!important` here",
                      "Done ! now we continue", "type ! cd .. please"]:
            with self.subTest(noise=noise):
                self.assertEqual(last([REAL, noise]), cmd("gcloud auth login"))

    # The input line is "❯" + U+00A0; it and everything below are ignored, past messages too
    def test_prompt_with_nbsp_and_draft_ignored(self):
        lines = [REAL, "────", "❯" + NBSP + "! typed draft", "────", "  ! status line junk"]
        self.assertEqual(last(lines), cmd("gcloud auth login"))

    def test_past_message_ignored(self):
        self.assertEqual(last([REAL, "❯ ! my old message"]), cmd("gcloud auth login"))

    def test_boxed_prompt_ignored(self):
        self.assertIsNone(last(["│ ❯ ! draft │"]))

    # Several lines → not pasted
    def test_backslash_continuation(self):
        self.assertEqual(last(["  ! gh pr create \\", "      --draft"]), {"problem": "multiline"})

    def test_indented_continuation(self):
        self.assertEqual(last(["  ! rm -rf /tmp/proj/build/cache /tmp/proj", "    /build/out"]), {"problem": "multiline"})

    def test_fills_width(self):
        line = "  ! " + "x" * 36
        self.assertEqual(last([line, ""], width=40), {"problem": "multiline"})
        self.assertEqual(last([line, ""], width=80), cmd("x" * 36))

    def test_next_suggestion_same_indent_is_not_continuation(self):
        self.assertEqual(last(["  ! a one", "  ! b two"]), cmd("b two"))
        self.assertEqual(last(["  ! a one", "  plain text"]), cmd("a one"))

    # Control characters
    def test_control_chars(self):
        self.assertEqual(last(["`! ls\rrm x`"]), {"problem": "control"})

    # Security: the grant command is never pasted
    def test_grant_not_pasted(self):
        self.assertEqual(last([REAL, "  ! my-grant 2h"]), {"problem": "grant"})
        self.assertEqual(last(["Type `! my_grant.py 1h`"]), {"problem": "grant"})

    def test_rows_to_lines_joins_wrapped(self):
        rows = [{"cells": [{"text": c} for c in "! ab"], "wrapped": True},
                {"cells": [{"text": "c"}, {"text": ""}], "wrapped": False},
                {"cells": [{"text": "x"}], "wrapped": False}]
        self.assertEqual(run_js(f"res = rowsToLines({json.dumps(rows)});"), ["! abc", "x"])


def md(text):
    return run_js(f"res = lastBangInMarkdown({json.dumps(text)});")


def entry(kind, content, **kw):
    return json.dumps({"type": kind, "message": {"role": kind, "content": content}, **kw})


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class FromTranscript(unittest.TestCase):
    """The markdown the agent wrote (transcript): backticks, fences and long lines as they are."""

    def test_plain_line(self):
        self.assertEqual(md("Run this to log in:\n\n! gcloud auth login\n"), cmd("gcloud auth login"))

    def test_inline_in_a_sentence(self):
        self.assertEqual(md("Type `! fric --review` in the prompt and tell me."), cmd("fric --review"))
        self.assertEqual(md("Run ``! echo `date` `` now"), cmd("echo `date`"))

    def test_list_and_quote(self):
        self.assertEqual(md("- ! gh auth login"), cmd("gh auth login"))
        self.assertEqual(md("> ! gh auth status"), cmd("gh auth status"))

    def test_fenced_block(self):
        self.assertEqual(md("Run:\n\n```bash\n! gh auth login --web\n```\nthen tell me."), cmd("gh auth login --web"))

    def test_fenced_block_several_commands(self):
        self.assertEqual(md("```\n! git fetch\n! git status\n```"), cmd("git status"))

    def test_multiline_backslash(self):
        # backslash + newline go exactly, as in the shell; the next line's whitespace stays
        self.assertEqual(md("```\n! gh pr create \\\n  --draft \\\n  --title x\n```"),
                         cmd("gh pr create   --draft   --title x"))
        self.assertEqual(md("! gh pr create \\\n  --draft"), cmd("gh pr create   --draft"))
        self.assertEqual(md("```\n! rm -rf /tmp/x/\\\nbuild\n```"), cmd("rm -rf /tmp/x/build"))

    def test_multiline_quoted_block(self):
        self.assertEqual(md("> ! gh pr list \\\n>  --draft"), cmd("gh pr list  --draft"))

    def test_multiline_and_or_pipe(self):
        self.assertEqual(md("```\n! cd /tmp/x &&\n  make ||\n  echo failed |\n  tee log\n```"),
                         cmd("cd /tmp/x && make || echo failed | tee log"))

    def test_multiline_that_cannot_be_joined(self):
        for text in [
            "```\n! cat > f <<EOF\nhi\nEOF\n```",                    # heredoc
            "```\n! make  # build\nls\n```",                          # comment
            "```\n! cd /tmp/x &&\n  make\nls -la\n```",                # a plain line break
            "```\n! rm -rf cache/do\nmake\n```",                       # no "then/do" guessing
            "```\n! echo then\nrm -rf x\n```",
            "```\n! git commit -m \"title\nbody\"\n```",               # newline inside quotes
            "```\n! server &\nclient\n```",
            "```\n! a;\nb\n```",
            "```\n! cat f\n| grep x\n```",                             # leading pipe
            "```\n! gh auth login\n? Where do you use GitHub?\n> GitHub.com\n```",  # sample output
            "```\n! cd x\nmake\n! ls\n```",                            # mixed block
            "```\n! echo a\\\\\nb\n```",                               # even backslashes: literal
            "```\n! rm -rf \\\n# keep\nbuild\n```",                     # comment after continuation
            "```\n! make &&\n  test \\\n```",                       # ends in a continuation
            "! rm -rf /tmp/cache\n  /tmp/other",                       # indented line, no "\"
        ]:
            with self.subTest(text=text):
                self.assertEqual(md(text), {"problem": "multiline"})

    def test_single_line_with_hash_or_heredoc_is_pasted(self):
        self.assertEqual(md("`! gh issue comment 1 --body 'see #3 and #4'`"),
                         cmd("gh issue comment 1 --body 'see #3 and #4'"))
        self.assertEqual(md("! cat <<< hello"), cmd("cat <<< hello"))

    def test_fence_with_backticks_in_info_is_inline_code(self):
        self.assertEqual(md("``` ! ls ```\n\nmore text\n\n`! pwd` later"), cmd("pwd"))
        self.assertEqual(md("``` ! ls ```"), cmd("ls"))

    def test_unclosed_fence_is_not_a_suggestion(self):
        self.assertIsNone(md("```\n! rm -rf x\nand then some prose"))

    def test_bidi_and_c1_are_control(self):
        self.assertEqual(md("`! ls ‮ txt.exe`"), {"problem": "control"})
        self.assertEqual(md("`! ls \u0085x`"), {"problem": "control"})

    def test_long_line_is_one_command(self):
        long = "gh pr create --draft --base main --title 'A long title' --body '" + "word " * 60 + "'"
        self.assertEqual(md("Please run:\n\n! " + long + "\n\nThanks."), cmd(long))

    def test_last_wins(self):
        self.assertEqual(md("! first one\n\nor `! second one`\n\n```\n! third one\n```"), cmd("third one"))

    def test_none(self):
        for text in ["no suggestion", "if ! grep -q x f; then", "`!important`", "a != b", "wow!",
                     "```\nif ! grep -q x f; then\n  echo\nfi\n```"]:
            with self.subTest(text=text):
                self.assertIsNone(md(text))

    def test_grant_and_control(self):
        self.assertEqual(md("`! my-grant 2h`"), {"problem": "grant"})
        self.assertEqual(md("```\n! true &&\n  my_grant.py 1h\n```"), {"problem": "grant"})
        self.assertEqual(md("`! ls\rrm x`"), {"problem": "control"})

    def test_last_turn_only(self):
        jsonl = "\n".join([
            '{"cut line',
            entry("assistant", [{"type": "text", "text": "old: `! old cmd`"}]),
            entry("user", "thanks, now something else"),
            entry("assistant", [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "Let me check."}]),
            entry("assistant", [{"type": "tool_use", "id": "1", "name": "Bash", "input": {}}]),
            entry("user", [{"type": "tool_result", "tool_use_id": "1", "content": "! not this"}]),
            entry("user", "<system-reminder>x</system-reminder>", isMeta=True),
            entry("assistant", [{"type": "text", "text": "! from a subagent"}], isSidechain=True),
            entry("assistant", [{"type": "text", "text": "Run:\n\n! new cmd"}]),
            '{"type": "last-prompt"}',
        ])
        self.assertEqual(run_js(f"res = lastTurnText({json.dumps(jsonl)});"), "Let me check.\n\nRun:\n\n! new cmd")
        self.assertEqual(run_js(f"res = lastBangInMarkdown(lastTurnText({json.dumps(jsonl)}));"), cmd("new cmd"))

    def test_no_suggestion_in_last_turn(self):
        jsonl = "\n".join([entry("assistant", [{"type": "text", "text": "`! old cmd`"}]),
                           entry("user", [{"type": "text", "text": "ok"}]),
                           entry("assistant", [{"type": "text", "text": "Done."}])])
        self.assertIsNone(run_js(f"res = lastBangInMarkdown(lastTurnText({json.dumps(jsonl)}));"))


    def test_notifications_and_agent_messages_are_not_boundaries(self):
        jsonl = "\n".join([
            entry("user", "please check it"),
            entry("assistant", [{"type": "text", "text": "Run `! gh auth login`"}]),
            entry("user", "<task-notification>done</task-notification>", origin={"kind": "task-notification"}),
            entry("assistant", [{"type": "text", "text": "Noted."}]),
            entry("user", "\n\n<pasted_content id=\"x1\">\n<hc from=\"t5s\">child finished</hc>\n</pasted_content id=\"x1\">"),
            entry("assistant", [{"type": "text", "text": "Ok."}]),
        ])
        self.assertEqual(run_js(f"res = lastBangInMarkdown(lastTurnText({json.dumps(jsonl)}));"), cmd("gh auth login"))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ReadTranscript(unittest.TestCase):
    """READ_TRANSCRIPT with a temporary HOME: cc file → session_id → tail of the transcript."""

    def run_sh(self, home, term="t9"):
        script = run_js("res = READ_TRANSCRIPT;")
        env = home_env(home, {"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
        return subprocess.run([*SH, "-c", script, "sh", term], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=30)

    def test_finds_the_session_in_any_profile(self):
        with tempfile.TemporaryDirectory() as home:
            cc = os.path.join(home, ".cache", "my-herdr", "cc")
            os.makedirs(cc)
            with open(os.path.join(cc, "t9.json"), "w") as f:
                json.dump({"v": 3, "terminal": "t9", "session_id": "abc-123"}, f)
            proj = os.path.join(home, ".claude-personal", "projects", "-some-dir")
            os.makedirs(proj)
            with open(os.path.join(proj, "abc-123.jsonl"), "w") as f:
                f.write(entry("assistant", [{"type": "text", "text": "`! ls`"}]) + "\n")
            out = self.run_sh(home)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(run_js(f"res = lastBangInMarkdown(lastTurnText({json.dumps(out.stdout)}));"), cmd("ls"))

    def test_no_cc_file_or_no_transcript(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(self.run_sh(home).returncode, 3)
            cc = os.path.join(home, ".cache", "my-herdr", "cc")
            os.makedirs(cc)
            with open(os.path.join(cc, "t9.json"), "w") as f:
                json.dump({"session_id": "abc-123"}, f)
            self.assertEqual(self.run_sh(home).returncode, 4)

PICK_STUBS = """
const store = {}; const log = { pasted: [], notes: [], clip: "before" };
globalThis.shared = (k) => store[k]; globalThis.setShared = (k, v) => { store[k] = v; };
globalThis.focused = () => ({ terminal: "t1", shown: null });
globalThis.run = (c) => { if (c === "terminal.paste") log.pasted.push(log.clip); };
globalThis.notify = (n) => { log.notes.push(n.title); };
const timers = [];
const cx = { read_from_clipboard: () => log.clip, write_to_clipboard: (t) => { log.clip = t; }, timer: { after: (ms, fn) => timers.push(fn) } };
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PastePicked(unittest.TestCase):
    """The my-commands dialog's pick, pasted by my-tabs (bang.js pastePicked): its timer outlives the dialog."""

    def pick(self, value, after=""):
        return run_js(PICK_STUBS + f"store[PICKED] = {value};\npastePicked(cx);\n{after}\n"
                      "timers.forEach((f) => f(cx));\nres = {...log, left: store[PICKED] ?? null};")

    def test_pastes_and_restores(self):
        r = self.pick('{ text: "fric --review", terminal: "t1", at: Date.now() }')
        self.assertEqual(r["pasted"], ["fric --review"])
        self.assertEqual(r["clip"], "before")
        self.assertEqual(r["notes"], ["Command pasted"])
        self.assertIsNone(r["left"])

    def test_focus_moved(self):
        r = self.pick('{ text: "x", terminal: "t2", at: Date.now() }')
        self.assertEqual((r["pasted"], r["notes"]), ([], ["Not pasted"]))

    def test_stale_bad_or_missing(self):
        for v in ('{ text: "x", terminal: "t1", at: Date.now() - 60000 }', '{ text: "x", terminal: "t1" }', "null", '"x"'):
            r = self.pick(v)
            self.assertEqual((r["pasted"], r["notes"]), ([], []), v)
        r = self.pick('{ text: "x\\nrm -rf ~", terminal: "t1", at: Date.now() }')
        self.assertEqual((r["pasted"], r["notes"]), ([], ["Not pasted"]))

    def test_no_text_in_clipboard(self):
        r = run_js(PICK_STUBS + 'log.clip = undefined; store[PICKED] = { text: "x", terminal: "t1", at: Date.now() };'
                   "pastePicked(cx); res = { n: timers.length, clip: log.clip };")
        self.assertEqual(r, {"n": 0, "clip": "x"})


if __name__ == "__main__":
    unittest.main()

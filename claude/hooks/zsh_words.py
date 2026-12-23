#!/usr/bin/env python3
"""PreToolUse hook on Bash (my-herdr): avoids the zsh stumble with variables.

In zsh, `m="--model sonnet"; cmd $m` passes ONE argument ("--model sonnet"), and `R="python3 -I x.py";
$R arg` looks for a command named "python3 -I x.py". It happens in real work (an agent
that never starts, an empty git diff). If the command assigns a variable with spaces and then uses
it unquoted, it is denied with the explanation, so it gets rewritten before it fails.

Only when the shell is zsh; ignores commands that carry an `sh -c '…'`/`bash -c '…'` script (words do
split there). Uses inside heredocs, single quotes and `[[ ]]` do not count, since there is no word
splitting there (or not even expansion). Disabled with MY_HERDR_NO_ZSH_GUARD=1.
"""
import functools, json, os, re, sys, time

_T0 = time.monotonic()   # the hook's start, for the decision log's time budget

# Every scan here is linear: a command can be megabytes long and the hook has a 5 s timeout.
# [^"\s]* up to the FIRST blank (not [^"]*): an unclosed quote is then one linear scan, not a quadratic one.
ASSIGN = re.compile(r"""(?:^|[;&|\s(])([A-Za-z_]\w*)=(?:"([^"\s]*\s[^"]*)"|'([^'\s]*\s[^']*)')""")
# A use of any variable, $X or ${X}; the character before it is checked apart (see problem()).
USE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")


HEREDOC = re.compile(r"""(?<!<)<<(?!<)-?\s*(['"]?)([A-Za-z_]\w*)\1""")


@functools.lru_cache(maxsize=2)   # problem() and modifier_problem() mask the same command
def mask(cmd):
    """The command with spaces (same length) over what is not word-split: heredoc bodies, text in
    single quotes (outside double quotes) and the inside of [[ ]]."""
    # 1) Heredocs: from the end of the line with <<END up to the END line (included). Bodies are blanked in
    # order into one list, never by rebuilding the string (linear); [body, done) is the last blanked body.
    # The searches read cmd: a blanked body holds no newline and no END line, so they find what they would find
    # on the blanked text when they start past the bodies.
    out, body, done = list(cmd), 0, 0
    for m in HEREDOC.finditer(cmd):
        if m.end() < body:               # a second <<END on the line of the last one: its body comes after
            start = body - 1
        else:                            # in the last body (blanked: no newline there) or past it
            start = cmd.find("\n", max(m.end(), done))
        if start < 0:
            continue
        end = re.compile(r"^[ \t]*%s[ \t]*$" % re.escape(m.group(2)), re.M).search(cmd, max(start + 1, done))
        # only the part not blanked yet: many <<E on one line share one body start
        lo, body, done = max(start + 1, done), start + 1, end.end() if end else len(cmd)
        out[lo:done] = " " * max(done - lo, 0)
    s = "".join(out)
    # 2) Single quotes outside double quotes (honouring backslashes).
    i, double, out = 0, False, list(s)
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            double = not double
        elif c == "'" and not double:
            j = s.find("'", i + 1)
            j = len(s) - 1 if j < 0 else j
            for k in range(i, j + 1):
                out[k] = " "
            i = j + 1
            continue
        i += 1
    s = "".join(out)
    # 3) [[ … ]]: no word splitting. An unclosed [[ takes the rest of its line and is left as it is (linear).
    return re.sub(r"\[\[.*?(?:\]\]|$)", lambda m: " " * len(m.group(0)) if m.group(0).endswith("]]") else m.group(0),
                  s, flags=re.M)


# zsh history modifiers after an unbraced parameter: "$ref:claude/x" is read as $ref with the modifier :c.
MODIFIER = re.compile(r"(?<![\\$])\$([A-Za-z_]\w*|\d)(:[A-Za-z&])")


def modifier_problem(cmd):
    """'$name:x' (x a letter) outside single quotes and heredocs, or None."""
    if re.search(r"\b(?:ba|z|da)?sh\s+-c\s+['\"]", cmd):
        return None
    m = MODIFIER.search(mask(cmd))
    return m.group(1) + m.group(2) if m else None


def problem(cmd):
    """Name of the misused variable, or None."""
    if re.search(r"\b(?:ba|z|da)?sh\s+-c\s+['\"]", cmd):
        return None
    masked = mask(cmd)
    # Unquoted use of X after its assignment: $X or ${X} right where the assignment ends, or later, not
    # preceded by " \ or a word character, with an even number of " between the two (outside double quotes).
    # One pass over the uses keeps, per (name, parity of the " before it), the last such use.
    at, last, quotes, prev = {}, {}, 0, 0
    for u in USE.finditer(masked):
        name, i = u.group(1) or u.group(2), u.start()
        quotes, prev = quotes + masked.count('"', prev, i), i
        at[i] = name
        if not re.match(r"[\"\\\w]", masked[i - 1:i]):
            last[(name, quotes % 2)] = i
    quotes, prev = 0, 0
    for m in ASSIGN.finditer(cmd):
        name, end = m.group(1), m.end()
        quotes, prev = quotes + masked.count('"', prev, end), end
        if at.get(end) == name or last.get((name, quotes % 2), -1) > end:
            return name
    return None


LAST = None   # the rule id of this run's deny, for the decision log
TIMEOUT = 10   # this hook's timeout in claude/settings.my-herdr.json


def _log_bounded(hook, rule, decision, timeout):
    """The decision log row, after the answer is flushed: the import and the write run in a daemon thread
    waited for within this hook's budget (decision_log.budget, inlined: no import outside the thread)."""
    try:
        import threading

        def write():
            sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
            import decision_log
            decision_log.record(hook, rule, decision)
        left = max(0.0, min(0.25, _T0 + timeout - 3.0 - time.monotonic()))
        if left > 0:
            t = threading.Thread(target=write, daemon=True)
            t.start()
            t.join(left)
    except BaseException:
        pass


def main():
    global LAST
    if os.environ.get("MY_HERDR_NO_ZSH_GUARD") or not os.environ.get("SHELL", "").endswith("zsh"):
        return 0
    try:
        ev = json.load(sys.stdin)
    except ValueError:
        return 0
    if ev.get("tool_name") != "Bash":
        return 0
    cmd = ((ev.get("tool_input") or {}).get("command") or "")
    mod = modifier_problem(cmd)
    if mod:
        name, letter = mod.split(":", 1)
        name = name if len(name) <= 40 else name[:37] + "..."   # bounded excerpt
        mod = f"{name}:{letter}"
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
              "permissionDecisionReason": f"my-herdr: in zsh, ${mod} reads ':{letter}' as a modifier of ${name} "
              f"(e.g. :c, :h, :t), not as text: the command would get something else. Use braces: ${{{name}}}:{letter}…"}}))
        LAST = "zsh-modifier"
        return 0
    n = problem(cmd)
    if n:
        n = n if len(n) <= 40 else n[:37] + "..."   # bounded excerpt
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
              "permissionDecisionReason": f"my-herdr: in zsh, ${n} (assigned with spaces) arrives as ONE single word: "
              f"it is not split into arguments and does not work as a command. If one word is what you want, quote "
              f"every use (\"${n}\"); otherwise write the arguments or the command literally, use a function (f() {{ python3 -I x.py \"$@\"; }}) or an array (a=(--model sonnet); cmd \"${{a[@]}}\")."}}))
        LAST = "zsh-words"
    return 0


if __name__ == "__main__":
    rc = main()
    if LAST:
        sys.stdout.flush()
        _log_bounded("zsh_words", LAST, "deny", TIMEOUT)
        os._exit(rc)   # a log write still stuck in its thread does not keep the hook alive
    sys.exit(rc)

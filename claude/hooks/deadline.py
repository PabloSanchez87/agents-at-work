"""Fail-closed deadline of the guard hooks.

Claude Code treats a hook that runs past its timeout (claude/settings.my-herdr.json) as a non-blocking error and
runs the tool call unchecked. A guard's `__main__` calls supervise() before anything else: it runs the hook in a
child process (the same Python, `-I`), which inherits stdin and reads the event itself, and waits for it. ONE
deadline, `timeout - MARGIN` seconds from that call, covers reading the event, the analysis and reading the
answer back. Then it prints exactly one answer and flushes it: the child's, or a fixed `ask` when the child is
late, crashes or prints anything but one PreToolUse decision. On time out the ask goes out first; killing the
child comes after. A process of its own, not a thread: a thread cannot run while the analysis is inside one long
`re` call (it holds the GIL). Ask, not deny: a slow machine never locks the user out, and nothing passes
silently; the grant does not lift it. The child writes to a temporary file, never a pipe: on native Windows a pipe
would wait for any grandchild (git) still holding it.

Decision log: the child marks a deny or ask with a top-level "myRule" key (publish_gate.answer() and
secrets_guard.emit() add it only when sys.my_herdr_supervised is set, which only this supervisor's child code does:
an attribute, not an import, so the child pays nothing for it). It is removed here before printing, so Claude Code gets the same JSON
as without it, and once the answer is out this process appends the row (decision_log.record()) in a daemon thread
waited for at most LOG_MAX and never past the analysis deadline the base already had: the hook never exits later
than it could before. A fixed ask for a bad or failed answer is logged with the rule "deadline"; an ask because the
child ran out of time is not logged (no time is left for it).
"""
import json, os, subprocess, sys, tempfile, time

# Seconds kept between the deadline and the hook's timeout in settings, for Python's start-up (twice: this process
# and the child) and imports; slower on native Windows, and under load.
MARGIN = 5
MAX_ANSWER = 64 * 1024   # bytes of the answer Claude Code gets (without the "myRule" tag); more is not an answer
TAG_ROOM = 128   # extra bytes read back for the "myRule" tag (a rule id is at most 40 characters)
DECISIONS = {"allow", "deny", "ask"}
LOG_MAX = 0.25   # the longest a hook waits for its log row


def ask(who):
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "ask",
        "permissionDecisionReason": f"my-herdr {who}: the check took too long or failed; the user decides."}})


def answer_of(out):
    """(text, decision, rule) of the child's output: text "" if it is empty (no decision); else one PreToolUse
    decision on one line, without its "myRule" key. None if it is anything else."""
    text = out.strip()
    if not text:
        return "", None, None
    try:
        o = json.loads(text) if "\n" not in text else None
    except ValueError:
        return None
    h = o.get("hookSpecificOutput") if isinstance(o, dict) else None
    ok = isinstance(h, dict) and h.get("hookEventName") == "PreToolUse" and h.get("permissionDecision") in DECISIONS
    if not ok:
        return None
    rule = None
    if "myRule" in o:
        rule = o.pop("myRule")
        text = json.dumps(o)
    return text, h.get("permissionDecision"), rule


def answer_from(data):
    """answer_of() of the child's raw bytes, with the base's size rule: the bytes read back, line ending included,
    minus the "myRule" tag's own bytes, are at most MAX_ANSWER (so the tag never turns a deny into an ask)."""
    if len(data) > MAX_ANSWER + TAG_ROOM:
        return None
    raw = data.decode("utf-8", "replace")
    got = answer_of(raw)
    if got is None:
        return None
    tag = len(raw.strip().encode("utf-8")) - len(got[0].encode("utf-8")) if got[2] is not None else 0
    if not 0 <= tag <= TAG_ROOM or len(data) - tag > MAX_ANSWER:
        return None
    return got


def log(module, decision, rule, until):
    """The decision's row in the decision log. The import and the write run in a daemon thread, waited for at most
    LOG_MAX and never past `until`; the caller exits with os._exit right after, which ends a write still stuck."""
    try:
        import threading

        def write():
            import decision_log
            decision_log.record(module, rule, decision)
        left = min(LOG_MAX, until - time.monotonic())
        if left > 0:
            t = threading.Thread(target=write, daemon=True)
            t.start()
            t.join(left)
    except BaseException:
        pass


def say(text):
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except Exception:
        os._exit(2)   # no answer could be written: a blocking error, never a silent pass


def supervise(module, timeout, who):
    """Run `module.run()` in a child and answer for it within `timeout - MARGIN` seconds; never returns."""
    end = time.monotonic() + timeout - MARGIN
    here = os.path.dirname(os.path.realpath(__file__))
    code = (f"import sys; sys.path.insert(0, {here!r}); sys.my_herdr_supervised = True; import {module}; "
            f"{module}.run()")
    out, child = None, None
    try:
        with tempfile.TemporaryFile() as fout:
            child = subprocess.Popen([sys.executable, "-I", "-c", code], stdout=fout, stderr=subprocess.DEVNULL)
            try:
                rc = child.wait(max(end - time.monotonic(), 0.1))
            except subprocess.TimeoutExpired:
                say(ask(who) + "\n")   # first the answer, then the cleanup
                try:
                    child.kill()
                    child.wait(1)
                finally:
                    os._exit(0)
            if rc == 0:
                fout.seek(0)
                data = fout.read(MAX_ANSWER + TAG_ROOM + 1)
                if time.monotonic() < end:
                    out = answer_from(data)
    except Exception:
        out = None
    if out is None:
        say(ask(who) + "\n")
        log(module, "ask", "deadline", end)
    else:
        text, decision, rule = out
        say(text + ("\n" if text else ""))
        if decision in ("deny", "ask"):
            log(module, decision, rule, end)
    os._exit(0)

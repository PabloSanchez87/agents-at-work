#!/usr/bin/env python3
"""PermissionDenied hook (my-herdr): Claude Code runs it when auto mode denies a tool call (also when auto mode
could not evaluate it or its classifier was unavailable). It only writes one row to the decision log
(claude/hooks/decision_log.py): hook "auto-mode", the rule from the start of the event's `reason`, decision "deny".

The rule is a fixed id: a known classifier category in brackets at the start of `reason` (CATEGORIES:
`[Irreversible Local Destruction]` → `irreversible-local-destruction`), `other-category` for any other bracketed
label (a label could carry a project name), else `unevaluated` / `unavailable` / `other`. Nothing of `reason` or
`tool_input` is stored. It prints nothing and always exits 0: this event takes no decision from it. Seen a category
that is not in CATEGORIES? Add it here (a reviewed change), never store it as it comes.

Claude Code has no event for a deny rule or for the user declining a prompt (checked against its hooks reference),
so those are not counted.
"""
import json, os, re, sys, time

_T0 = time.monotonic()   # the hook's start, for the decision log's time budget
TIMEOUT = 10   # this hook's timeout in claude/settings.my-herdr.json

CATEGORY = re.compile(r"\[([A-Za-z][A-Za-z ]{0,39})\]")
# Classifier categories seen in Claude Code's docs and in our own denials, lower case → fixed rule id.
CATEGORIES = {"irreversible local destruction": "irreversible-local-destruction",
              "undermining oversight": "undermining-oversight"}


def rule_of(reason):
    if not isinstance(reason, str):
        return "other"
    head = reason.strip()[:200]
    m = CATEGORY.match(head)
    if m:
        return CATEGORIES.get(" ".join(m.group(1).lower().split()), "other-category")
    low = head.lower()
    if "could not evaluate" in low:
        return "unevaluated"
    if "unavailable" in low:
        return "unavailable"
    return "other"


def main():
    """The rule of the event on stdin, or None. Writes nothing: the script's entry point logs it."""
    try:
        ev = json.loads(sys.stdin.buffer.read(1 << 20).decode("utf-8", "replace"))
    except Exception:
        return None
    return rule_of(ev.get("reason")) if isinstance(ev, dict) else None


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


if __name__ == "__main__":
    try:
        rule = main()
        if rule:
            _log_bounded("auto-mode", rule, "deny", TIMEOUT)
    except BaseException:
        pass
    os._exit(0)   # a log write stuck in its thread cannot keep the hook alive

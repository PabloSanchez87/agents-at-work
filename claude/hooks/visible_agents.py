#!/usr/bin/env python3
"""PreToolUse hook on the Agent tool (my-herdr): inside herdr, asks the user before a hidden subagent.

A subagent started with Claude Code's Agent tool runs hidden: the user cannot watch it or step into it in herdr.
Agents the user may want to see (reviews, long or parallel work) are launched with `spawn-child` instead. This
hook stops at the moment of acting, which a rule in a skill cannot do.

Silent (no output, exit 0):
- outside herdr (no HC_TERMINAL_ID), or in a Claude Code session started by another one (`claude -p` from an
  agent's Bash: hc_common.nested);
- in a child agent (its terminal has a parent): children run unattended and an ask would block them;
- for read-only lookup types (LOOKUP) without a model override: the "short query only I need" case.
Anything else asks, with a reason that names the way out. Ask, not deny: a deny is invisible to the user and
would forbid every legitimate hidden subagent."""
import json, os, sys, time

_T0 = time.monotonic()   # the hook's start, for the decision log's time budget

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # hc_common (-I leaves this folder out)

LOOKUP = {"Explore", "claude-code-guide", "web-fetch", "statusline-setup"}


def nested(env):
    """A Claude Code session started by another one (hc_common.nested): its terminal is the outer session's."""
    from hc_common import nested as n
    return n(env)


def is_child(t, hc=None):
    """True when terminal t has a parent. hc: the hc_json to use (tests pass their own). hc not answering → False
    (treated as a main session, so it asks)."""
    if hc is None:
        from hc_common import hc_json as hc
    d = hc("get", t)
    return isinstance(d, dict) and bool(d.get("parent"))


def reason(ti):
    """The reason line, or "" when the call passes silently (lookup type, no model override)."""
    kind = ti.get("subagent_type") or "general-purpose"
    model = ti.get("model")
    if kind in LOOKUP and not model:
        return ""
    what = kind + (", model " + str(model) if model else "") + (", background" if ti.get("run_in_background") else "")
    return ("Hidden subagent (" + what + "): you will not see it in herdr. Allow it for a short lookup only this agent "
            "needs; otherwise reject and say 'visible', and it will be launched with spawn-child.")


def decide(event, env=None, hc=None):
    """The hook's JSON answer for a PreToolUse event, or None to stay silent."""
    env = os.environ if env is None else env
    t = env.get("HC_TERMINAL_ID")
    if not t or event.get("tool_name") not in ("Agent", "Task"):
        return None
    why = reason(event.get("tool_input") or {})
    if not why or nested(env) or is_child(t, hc):
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                   "permissionDecisionReason": why}}


LAST = None   # the rule id of this run's ask, for the decision log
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
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    out = decide(event if isinstance(event, dict) else {})
    if out:
        print(json.dumps(out))
        LAST = "hidden-subagent"
    return 0


if __name__ == "__main__":
    rc = main()
    if LAST:
        sys.stdout.flush()
        _log_bounded("visible_agents", LAST, "ask", TIMEOUT)
        os._exit(rc)   # a log write still stuck in its thread does not keep the hook alive
    sys.exit(rc)

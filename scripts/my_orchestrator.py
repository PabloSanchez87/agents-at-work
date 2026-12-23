#!/usr/bin/env -S python3 -I
"""my-orchestrator: the user marks one Claude Code session as the orchestrator of the sessions linked to it.
Typed at the Claude Code prompt with `!` in front; an agent cannot run it (the hook claude/hooks/publish_gate.py denies it), except --show.

  my-orchestrator                 mark the session it is typed in
  my-orchestrator <t>             mark another terminal of this machine
  my-orchestrator --clear [<t>]   remove the mark (alone: from the session it is typed in)
  my-orchestrator --show          which sessions are orchestrators (read-only)

It writes the label my.orchestrator=1, only on a live main session (no parent) of this machine that runs Claude
Code. For a session on the other machine, type it there. Only --clear or the end of its terminal removes the mark."""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # python3 -I leaves this folder out: my_name
import my_name  # noqa: E402

LABEL = "my.orchestrator"
STAR = "★"
LOCAL = re.compile(r"t[0-9][0-9a-z]*\Z")   # an address of this machine (a name is resolved by hc get)


def is_claude(program):
    return isinstance(program, str) and my_name.hc_common.base(program) in ("claude-code", "claude")


def program_of(x):
    """What runs in terminal x (its `hc get`): `hc get --json` carries no "agent" (only `hc ls` rows do), so the
    agent of its `hc ls` row, else the app it reports (status.app)."""
    ls = my_name.hc_json("ls")
    row = next((r for r in (ls or {}).get("terminals") or [] if isinstance(r, dict)
                and r.get("address") == x.get("address")), None) if isinstance(ls, dict) else None
    status = x.get("status") if isinstance(x.get("status"), dict) else {}
    return (row or {}).get("agent") or status.get("app")


def target(arg):
    """(hc get of the terminal, None) or (None, why not)."""
    t = arg or os.environ.get("HC_TERMINAL_ID")
    if not t:
        return None, "not inside herdr (no HC_TERMINAL_ID): type it in the session's prompt as ! my-orchestrator"
    if "/" in t:
        return None, (f"{t} is on another machine: each machine marks only its own terminals; type "
                      "! my-orchestrator in that session")
    x = my_name.hc_json("get", t)
    if not isinstance(x, dict):
        return None, f"hc does not answer, or there is no terminal {t}"
    if "/" in (x.get("address") or "/") or not LOCAL.match(x["address"]):
        return None, f"{t} is not a terminal of this machine"
    if x.get("state", "live") != "live":
        return None, f"{t} is not live"
    return x, None


def show():
    d = my_name.hc_json("ls", "--label", f"{LABEL}=1")
    if not isinstance(d, dict):
        return 3, "my-orchestrator: hc does not answer"
    rows = [x for x in d.get("terminals") or [] if isinstance(x, dict) and x.get("address")
            and x.get("state", "live") == "live" and my_name.hc_common.is_agent(x.get("agent"))]
    if not rows:
        return 0, "No orchestrator."
    return 0, "\n".join(f"{STAR} {my_name.label_of(x['address'])}" for x in rows)


def mark(arg):
    x, why = target(arg)
    if not x:
        return 1, f"my-orchestrator: {why}. Nothing marked."
    program = program_of(x)
    if not is_claude(program):
        return 1, (f"my-orchestrator: {x['address']} does not run Claude Code ({program or 'no agent'}): "
                   "the orchestrator must be a Claude Code session. Nothing marked.")
    if x.get("parent"):
        return 1, (f"my-orchestrator: {x['address']} is a child of {x['parent']}: its parent is its boss, and the "
                   "orchestrator must be a main session. Nothing marked.")
    if not my_name.hc_label(x["address"], {LABEL: "1"}):
        return 3, "my-orchestrator: hc label failed. Nothing marked."
    return 0, (f"{STAR} Orchestrator: {my_name.label_of(x['address'], x)}, marked by the user. The main sessions "
               "linked to it directly learn it on their next prompt (within a minute); it hands out and merges "
               "their work, and grants no permissions (herdr-machines skill, \"Orchestrator\"). "
               f"Remove: ! my-orchestrator --clear{'' if arg is None else ' ' + x['address']}")


def clear(arg):
    x, why = target(arg)
    if not x:
        return 1, f"my-orchestrator: {why}. Nothing removed."
    if (x.get("labels") or {}).get(LABEL) is None:
        return 0, f"{my_name.label_of(x['address'], x)} is not an orchestrator."
    if not my_name.hc_label(x["address"], {LABEL: ""}):
        return 3, "my-orchestrator: hc label failed. Nothing removed."
    return 0, (f"Orchestrator removed: {my_name.label_of(x['address'], x)}. Its group learns it on its next prompt "
               "(within a minute).")


def main(argv):
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if argv == ["--show"]:
        code, text = show()
    elif argv[:1] == ["--clear"] and len(argv) <= 2:
        code, text = clear(argv[1] if len(argv) == 2 else None)
    elif len(argv) <= 1 and not any(a.startswith("-") for a in argv):
        code, text = mark(argv[0] if argv else None)
    else:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    my_name.say(text, sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")   # "★" and "·" on a Windows console or pipe
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))

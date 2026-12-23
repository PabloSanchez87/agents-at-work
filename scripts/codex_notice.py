#!/usr/bin/env python3
"""End-of-turn notices for a Codex child (spawn-child --agent=codex starts it).

  codex_notice.py <child> <parent> <name>

A Codex child cannot use hc send, and herdr types a note into the parent only when a child blocks or
exits, not when it ends a turn. This program runs as the hc terminal notice-<name>, a child of the Codex
child (so it ends with it), and each time the child ends a turn it sends the parent one line:
"<name>: turn N done[, REPORT-END seen]; read it with hc read <child> --lines 400".
It waits with hc wait (never a busy loop) and stops when the child is no longer live.
"""
import json, os, re, subprocess, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "claude", "hooks"))

CAP = 60          # maximum seconds inside one hc wait before looking at the state again
POLL = 3          # first pause when hc wait fails or returns at once (the child sits idle)
MAX_PAUSE = 30    # the pause doubles while the child stays idle, up to this
NAME = re.compile(r"[A-Za-z0-9_/.-]{1,64}")


def hc(*args, timeout=30):
    return subprocess.run(["hc", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL, timeout=timeout)


def look(child, run=hc):
    """(terminal state, agent state, turn), or (None, None, None) if the child cannot be read."""
    try:
        d = json.loads(run("get", child, "--json").stdout)
    except (ValueError, OSError, subprocess.SubprocessError):
        return None, None, None
    if not isinstance(d, dict) or "error" in d:
        return None, None, None
    st = d.get("status") if isinstance(d.get("status"), dict) else {}
    return d.get("state"), st.get("state"), d.get("turn")


def report_seen(screen):
    """True if the last REPORT-BEGIN line on the screen is followed by a REPORT-END line. A marker is a line of its
    own (Codex may draw a bullet before it): the brief, still on screen, names both markers inside a sentence."""
    lines = [l.strip().lstrip("•").strip() for l in screen.splitlines()]
    begins = [i for i, l in enumerate(lines) if l == "REPORT-BEGIN"]
    return bool(begins) and "REPORT-END" in lines[begins[-1] + 1:]


def message(name, child, turn, seen):
    return "%s: turn %s done%s; read it with hc read %s --lines 400" % (
        name, turn, ", REPORT-END seen" if seen else "", child)


def wait(child, pause=POLL, run=hc, sleep=time.sleep, clock=time.time):
    """hc wait <child> (returns when it stops working, blocks or exits), capped at CAP s. If hc wait fails
    or returns at once (the child is already stopped), sleeps `pause` s instead: never a busy loop.
    Returns True if hc wait really waited."""
    t0 = clock()
    try:
        ok = run("wait", child, "--timeout", str(CAP), timeout=CAP + 15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok or clock() - t0 < 1:
        sleep(pause)
        return False
    return True


def report_row(child):
    """The child's report in reports.csv: it ended a turn with REPORT-END. Never fails."""
    try:
        import decision_log
        decision_log.record_report("report-end", child)
    except Exception:
        pass


def serve(child, parent, name, run=hc, waiter=None):
    waiter = waiter or (lambda c, p: wait(c, p, run))
    last, pause = None, POLL
    while True:
        state, agent, turn = look(child, run)
        if state != "live":
            return 0   # finished or gone: herdr already tells the parent about an exit
        # A turn ended: done (or idle) on a turn not reported yet. Turn 0 is the start-up prompt.
        if agent in ("done", "idle") and turn and turn != last:
            screen = run("read", child, "--lines", "400").stdout or ""
            seen = report_seen(screen)
            if seen:
                report_row(child)
            r = run("send", parent, message(name, child, turn, seen), timeout=600)
            last = turn   # one try per turn: a parent that cannot be reached is not retried in a loop
            print("notice: turn %s -> %s (%s)" % (turn, parent, "sent" if r.returncode == 0 else "send failed"),
                  flush=True)
        # An idle child makes hc wait return at once: back off (3, 6, 12 … 30 s) until it works again.
        pause = POLL if waiter(child, pause) else min(pause * 2, MAX_PAUSE)


def main(argv):
    if len(argv) != 3 or not all(NAME.fullmatch(a or "") for a in argv):
        print(__doc__, file=sys.stderr)
        return 2
    return serve(*argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
